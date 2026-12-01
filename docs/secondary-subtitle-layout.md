# macOS secondary subtitle layout build

The `darwin-macos-build` branch consumes `ha1o0/mpv:zcopy`. Relative layout is
implemented by mpv commit `e2424f4f57`; application menu changes alone cannot
enable it in an older framework. `packages.lock.nix` records an immutable
archive and checksum, and the existing CI source resolver refreshes only the
macOS video source from the tracked branch.

The build now rejects source trees missing `secondary-sub-position`,
`secondary-sub-gap`, the layout implementation or its Meson entry. Packaged
arm64 **and** x86_64 slices must contain the new and existing subtitle options.
The native runtime probe checks that the default remains absolute, all three
position modes and the relative gap can change at runtime, and these changes
preserve primary/secondary absolute positions, scale, delay, selection, style
and HDR values.

Only the subtitle source requirement and its validation change. The complete
macOS GPU/Metal, curl/network, cache, FFmpeg, audio, signing and XCFramework
packaging recipes retain their existing settings. Legacy audio and iOS source
locks are not changed by this update.

Local review on 2026-12-01:

- 26 build-repository parser/verification/source-lock tests passed.
- The updated runtime capability probe passed against the new native library.
- The production Nix source derivation accepted the new archive and applied the
  existing macOS curl, playback and platform patches successfully.
- Eight mpv test groups passed, including subtitle style/layout, file loading,
  cached preview, options, audio format and channel maps.
- 23 absolute-mode rendered frames matched a pre-change build byte-for-byte,
  using the same dependencies/fonts. Cases include ASS override modes, mixed
  ASS/SRT, bitmap subtitles, styles, scale, position, delay and visibility.

These local checks do not replace the full runner build and checks of the
packaged universal framework. Use the existing `macos.verify` tag rule when
requesting a guaranteed self-hosted validation build without a Release; use a
normal macOS release tag with `LIBMPV_TAG_RUNNER=self-hosted` for publishing.

## ASS cue order correction (2026-12-01)

mpv `40ad906fd7` fixes relative positioning temporarily falling back to absolute
coordinates when ASS cues contain alignment, opacity, fades or authored positions.
Relative mode now consistently places the rendered secondary block above/below
the primary block; absolute mode still preserves the authored coordinates.
The real PGS/SUP + ASS regression covers tagged cues, simultaneous credits,
seeks and continuous frame stepping in both directions. It fails against the
previous packaged macOS framework and passes against the corrected library.
Eight native test groups and the 23-frame absolute-mode baseline comparison pass.
