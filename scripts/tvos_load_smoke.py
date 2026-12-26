#!/usr/bin/env python3
"""Load the bundled tvOS simulator frameworks and verify libmpv + MoltenVK/IOSurface."""
import argparse
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile


def run(args, **kwargs):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT, **kwargs).strip()


def simulator_selection(runtime_id=None):
    runtimes = json.loads(run(['xcrun', 'simctl', 'list', 'runtimes', '--json']))['runtimes']
    candidates = [
        r for r in runtimes
        if r.get('isAvailable') and (
            r['identifier'].startswith('com.apple.CoreSimulator.SimRuntime.tvOS-')
            if runtime_id in (None, 'auto')
            else r['identifier'] == runtime_id
        )
    ]
    if not candidates:
        raise RuntimeError(
            f'An available {runtime_id or "tvOS"} simulator runtime is required; no runtime is downloaded automatically'
        )
    runtime = max(candidates, key=lambda r: (tuple(map(int, r['version'].split('.'))), len(r['identifier'])))
    devices = json.loads(run(['xcrun', 'simctl', 'list', 'devicetypes', '--json']))['devicetypes']
    types = [d for d in devices if d.get('productFamily') == 'Apple TV' and 'Apple-TV-4K' in d['identifier']]
    if not types:
        raise RuntimeError('No compatible Apple TV 4K simulator device type is installed')
    return runtime['identifier'], sorted(types, key=lambda d: d['identifier'])[-1]['identifier']


SOURCE = r'''
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
int main(void) {
  void *library = dlopen("@rpath/Mpv.framework/Mpv", RTLD_NOW | RTLD_LOCAL);
  if (!library) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 1; }
  void *avformat = dlopen("@rpath/Avformat.framework/Avformat", RTLD_NOW | RTLD_LOCAL);
  const void *(*guess_format)(const char *, const char *, const char *) =
      avformat ? dlsym(avformat, "av_guess_format") : NULL;
  const void *(*find_input)(const char *) =
      avformat ? dlsym(avformat, "av_find_input_format") : NULL;
  if (!guess_format || !find_input || !guess_format("nut", NULL, NULL) ||
      !find_input("nut")) {
    fprintf(stderr, "Missing NUT cache snapshot muxer/demuxer\n"); return 8;
  }
  dlclose(avformat);
  unsigned long (*version)(void) = dlsym(library, "mpv_client_api_version");
  void *(*create)(void) = dlsym(library, "mpv_create");
  int (*option)(void *, const char *, const char *) = dlsym(library, "mpv_set_option_string");
  int (*initialize)(void *) = dlsym(library, "mpv_initialize");
  void (*destroy)(void *) = dlsym(library, "mpv_terminate_destroy");
  int (*get)(void *, const char *, int, void *) = dlsym(library, "mpv_get_property");
  if (!version || !create || !option || !initialize || !destroy) return 2;
  void *handle = create();
  if (!handle) return 3;
  if (option(handle, "config", "no") < 0 || option(handle, "vo", "null") < 0 || option(handle, "ao", "null") < 0) return 4;
  if (option(handle, "secondary-sub-style", "independent") < 0 ||
      option(handle, "secondary-sub-scale", "1.25") < 0 ||
      option(handle, "secondary-sub-position", "above") < 0 ||
      option(handle, "secondary-sub-position", "below") < 0 ||
      option(handle, "secondary-sub-gap", "12") < 0) return 6;
  int result = initialize(handle);
  int64_t cache_version = 0;
  if (!get || get(handle, "floe-cache-version", 4, &cache_version) < 0 ||
      cache_version != 4) {
    fprintf(stderr, "Missing working Floe cache v4 / libcurl backend\n"); return 9;
  }
  int64_t threads = 0, frames = 0;
  if (!get || get(handle, "options/hwdec-threads", 4, &threads) < 0 ||
      get(handle, "options/hwdec-extra-frames", 4, &frames) < 0 ||
      threads != 1 || frames != 2) return 7;
  destroy(handle);
  if (result < 0) { fprintf(stderr, "mpv_initialize: %d\n", result); return 5; }
  printf("LIBMPV_TVOS_LOAD_OK api=%lu cache=%lld\n", version(), (long long)cache_version);
  dlclose(library);
  return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', nargs='?', type=Path)
    parser.add_argument('--preflight', action='store_true')
    parser.add_argument('--runtime', default='auto', help='Installed tvOS runtime ID or auto')
    parser.add_argument('--iosurface', action='store_true', help='Verify real gpu-next / Vulkan / MoltenVK IOSurface output')
    parser.add_argument('--device', help='Use an already booted tvOS simulator instead of creating and deleting one')
    args = parser.parse_args()
    if args.device and args.preflight:
        parser.error('--device cannot be combined with --preflight')
    if not args.device:
        runtime, device_type = simulator_selection(args.runtime)
    if args.preflight:
        print(f'tvOS simulator smoke runtime: {runtime}; device type: {device_type}')
        return
    if args.root is None:
        parser.error('root is required unless --preflight is used')
    root = args.root.resolve()
    with tempfile.TemporaryDirectory(prefix='mpv-tvos-smoke-') as temp:
        directory = Path(temp)
        frameworks = directory / 'Frameworks'
        frameworks.mkdir()
        for xcframework in sorted(root.glob('*.xcframework')):
            metadata = plistlib.loads((xcframework / 'Info.plist').read_bytes())
            entries = [e for e in metadata['AvailableLibraries'] if e.get('SupportedPlatformVariant') == 'simulator']
            if len(entries) != 1:
                raise ValueError(f'{xcframework.name}: missing tvOS simulator slice')
            item = entries[0]
            shutil.copytree(xcframework / item['LibraryIdentifier'] / item['LibraryPath'], frameworks / item['LibraryPath'])
            for file in (frameworks / item['LibraryPath']).rglob('*'):
                file.chmod(file.stat().st_mode | 0o200)
            subprocess.run(['codesign', '--force', '--sign', '-', str(frameworks / item['LibraryPath'])], check=True)
        source = directory / 'smoke.c'
        extra = []
        samples = [[]]
        marker = 'LIBMPV_TVOS_LOAD_OK api='
        if args.iosurface:
            source = Path(__file__).with_name('ios_surface_smoke.c')
            extra = ['-F', str(frameworks), '-framework', 'Mpv',
                     '-framework', 'CoreVideo', '-framework', 'CoreFoundation']
            video = directory / 'red.y4m'
            video.write_bytes(b'YUV4MPEG2 W32 H32 F25:1 Ip A1:1 C420jpeg\nFRAME\n' +
                              bytes([81]) * 1024 + bytes([90]) * 256 + bytes([240]) * 256)
            hevc = source.with_name('fixtures') / 'hevc10-3840x1600.mp4'
            samples = [[str(video)], [str(hevc), '--verify-seek']]
            marker = 'LIBMPV_IOS_IOSURFACE_OK'
        else:
            source.write_text(SOURCE)
        executable = directory / 'smoke'
        sdk_path = run(['xcrun', '--sdk', 'appletvsimulator', '--show-sdk-path'])
        subprocess.run([
            'xcrun', '--sdk', 'appletvsimulator', 'clang',
            '-target', 'arm64-apple-tvos15.0-simulator',
            '-isysroot', sdk_path,
            '-Wl,-rpath,@executable_path/Frameworks',
            str(source), *extra, '-o', str(executable),
        ], check=True)
        subprocess.run(['codesign', '--force', '--sign', '-', str(executable)], check=True)
        device = args.device or run(['xcrun', 'simctl', 'create', 'libmpv-tvos-smoke', device_type, runtime])
        try:
            if not args.device:
                subprocess.run(['xcrun', 'simctl', 'boot', device], check=True)
                subprocess.run(['xcrun', 'simctl', 'bootstatus', device, '-b'], check=True, timeout=300)
            for sample in samples:
                output = run(['xcrun', 'simctl', 'spawn', device, str(executable), *sample], timeout=120)
                print(output)
                if marker not in output:
                    raise RuntimeError(f'Smoke test did not emit {marker}')
        finally:
            if not args.device:
                subprocess.run(['xcrun', 'simctl', 'shutdown', device], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                subprocess.run(['xcrun', 'simctl', 'delete', device], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == '__main__':
    main()
