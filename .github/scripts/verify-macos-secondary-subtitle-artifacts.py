#!/usr/bin/env python3
"""Check secondary subtitle styling and relative layout in packaged macOS slices.

The caller checks both CPU slices and their dependencies separately. This
probe loads the packaged frameworks in a fresh process and checks the registered
style/layout options plus independent text and bitmap HDR values.
"""

import argparse
import ctypes as C
import os
from pathlib import Path
import subprocess
import sys
import tempfile


REQUIRED_OPTIONS = (
    b"secondary-sub-style\0", b"secondary-sub-scale\0",
    b"secondary-sub-ass-style-overrides\0", b"secondary-sub-ass-styles\0",
    b"secondary-sub-hdr-peak\0", b"secondary-image-subs-hdr-peak\0",
    b"secondary-sub-position\0", b"secondary-sub-gap\0",
)


def check_slice(data, label):
    missing = [name[:-1].decode() for name in REQUIRED_OPTIONS if name not in data]
    if missing:
        raise ValueError("{}: missing subtitle capabilities: {}".format(label, ", ".join(missing)))


def probe_library(library):
    lib = C.CDLL(str(library))
    signatures = {
        "mpv_create": ([], C.c_void_p),
        "mpv_initialize": ([C.c_void_p], C.c_int),
        "mpv_set_option_string": ([C.c_void_p, C.c_char_p, C.c_char_p], C.c_int),
        "mpv_set_property_string": ([C.c_void_p, C.c_char_p, C.c_char_p], C.c_int),
        "mpv_get_property_string": ([C.c_void_p, C.c_char_p], C.c_void_p),
        "mpv_free": ([C.c_void_p], None),
        "mpv_terminate_destroy": ([C.c_void_p], None),
    }
    for name, (arguments, result) in signatures.items():
        getattr(lib, name).argtypes = arguments
        getattr(lib, name).restype = result
    handle = lib.mpv_create()
    if not handle:
        raise ValueError("Could not create the subtitle capability probe")
    try:
        options = {
            "config": "no", "terminal": "no", "vo": "null", "ao": "null",
            "secondary-sub-style": "independent",
            "sub-pos": "87", "secondary-sub-pos": "14",
            "sub-scale": "1.6", "secondary-sub-scale": "1.3",
            "sub-delay": "0.5", "secondary-sub-delay": "1.2",
            "secondary-sub-font": "sans-serif", "secondary-sub-font-size": "32",
            "secondary-sub-color": "#FFFFFF00", "secondary-sub-bold": "yes",
            "secondary-sub-border-size": "2", "secondary-sub-border-color": "#FF000000",
            "secondary-sub-border-style": "outline-and-shadow",
            "secondary-sub-shadow-offset": "3", "secondary-sub-back-color": "#C0000000",
            "secondary-sub-ass-style-overrides": "Bold=1",
            "sub-hdr-peak": "100", "secondary-sub-hdr-peak": "300",
            "image-subs-hdr-peak": "400", "secondary-image-subs-hdr-peak": "1000",
        }
        for name, value in options.items():
            result = lib.mpv_set_option_string(handle, name.encode(), value.encode())
            if result < 0:
                raise ValueError("Missing or invalid {}: {}".format(name, result))
        result = lib.mpv_set_option_string(handle, b"load-scripts", b"no")
        if result not in (0, -5):
            raise ValueError("Could not disable probe scripts")
        if lib.mpv_initialize(handle) < 0:
            raise ValueError("Could not initialize the subtitle capability probe")
        def read(name):
            pointer = lib.mpv_get_property_string(handle, name.encode())
            if not pointer:
                raise ValueError("Could not read {}".format(name))
            try:
                return C.string_at(pointer).decode("utf8")
            finally:
                lib.mpv_free(pointer)

        for name, expected in {
            "secondary-sub-style": "independent", "sub-hdr-peak": "100",
            "secondary-sub-hdr-peak": "300", "image-subs-hdr-peak": "400",
            "secondary-image-subs-hdr-peak": "1000",
            "secondary-sub-position": "absolute",
        }.items():
            actual = read(name)
            if actual != expected:
                raise ValueError("{} read back {} instead of {}".format(name, actual, expected))
        if float(read("secondary-sub-gap")) != 12:
            raise ValueError("The default relative gap must be 12")
        preserved = {name: read(name) for name in (
            "sub-pos", "secondary-sub-pos", "sub-scale", "secondary-sub-scale",
            "sub-delay", "secondary-sub-delay", "sid", "secondary-sid",
            "secondary-sub-style", "sub-hdr-peak", "secondary-sub-hdr-peak")}
        for mode in ("above", "below", "absolute"):
            for name, value in (("secondary-sub-gap", "24"), ("secondary-sub-position", mode)):
                if lib.mpv_set_property_string(handle, name.encode(), value.encode()) < 0:
                    raise ValueError("Could not change {} at runtime".format(name))
            if read("secondary-sub-position") != mode or float(read("secondary-sub-gap")) != 24:
                raise ValueError("Relative subtitle mode/gap did not round trip")
            for name, expected in preserved.items():
                if read(name) != expected:
                    raise ValueError("Relative layout changed unrelated property " + name)
    finally:
        lib.mpv_terminate_destroy(handle)
    print("Verified secondary subtitle styles and relative layout: {}".format(library))


def verify_package(package):
    frameworks = sorted(framework for framework in package.rglob("*.framework")
                        if (framework / "Versions/A" / framework.stem).is_file())
    libraries = [framework / "Versions/A/Mpv" for framework in frameworks
                 if framework.stem == "Mpv"]
    if not libraries:
        raise ValueError("No Mpv.framework binary found in {}".format(package))
    environment = os.environ.copy()
    environment["DYLD_FRAMEWORK_PATH"] = ":".join(
        sorted({str(framework.parent) for framework in frameworks}))
    for name in ("DYLD_LIBRARY_PATH", "DYLD_FALLBACK_FRAMEWORK_PATH",
                 "DYLD_FALLBACK_LIBRARY_PATH"):
        environment.pop(name, None)
    for library in libraries:
        architectures = subprocess.run(["lipo", "-archs", str(library)],
            check=True, capture_output=True, text=True, timeout=30).stdout.split()
        if set(architectures) != {"arm64", "x86_64"}:
            raise ValueError("Expected both arm64 and x86_64 in {}".format(library))
        with tempfile.TemporaryDirectory(prefix="mpv-subtitle-slices-") as temp:
            for architecture in architectures:
                thin = Path(temp) / architecture
                subprocess.run(["lipo", str(library), "-thin", architecture,
                                "-output", str(thin)], check=True,
                               capture_output=True, timeout=30)
                check_slice(thin.read_bytes(), str(library) + " " + architecture)
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--library", str(library)],
            env=environment, capture_output=True, text=True, timeout=30,
        )
        if result.returncode:
            raise ValueError("{}: {}".format(library, result.stderr.strip()))
        print(result.stdout.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", nargs="?", type=Path,
                        help="extracted directory containing the XCFrameworks")
    parser.add_argument("--library", type=Path, help="probe a native libmpv binary directly")
    args = parser.parse_args()
    if (args.package is None) == (args.library is None):
        parser.error("provide either a package directory or --library")
    try:
        if args.library is not None:
            probe_library(args.library.resolve())
        else:
            verify_package(args.package.resolve())
    except (OSError, AttributeError, ValueError, subprocess.SubprocessError) as error:
        print("macOS secondary subtitle artifact verification failed: {}".format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
