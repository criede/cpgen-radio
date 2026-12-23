# Linux release builds

The release targets are x86_64 desktop installations with public security
maintenance, including Debian LTS. Reviewed on 2026-09-12:

| Distribution | Package |
| --- | --- |
| Debian 12 | DEB |
| Debian 13 | DEB |
| Ubuntu 22.04 LTS | DEB |
| Ubuntu 24.04 LTS | DEB |
| Ubuntu 26.04 LTS | DEB |
| openSUSE Leap 16.0 | RPM |
| openSUSE Tumbleweed | RPM |

Lifecycle sources: [Debian releases](https://www.debian.org/releases/),
[Debian LTS](https://wiki.debian.org/LTS),
[Ubuntu lifecycle](https://ubuntu.com/about/release-cycle),
[openSUSE lifecycle](https://en.opensuse.org/Lifetime), and
[Leap support extension](https://news.opensuse.org/2025/09/03/leap-16-doubles-support/).
Debian 11 LTS ended in August 2026; Ubuntu 25.10's nine-month support ended in
July 2026; Leap 15.6 support ended in April 2026. Subscription-only Ubuntu
Pro/Legacy and Debian ELTS releases are outside this matrix. Development releases,
Slowroll beta, immutable/container-oriented editions and other CPU architectures
are outside this desktop package scope.

Review `build_all.sh` and `runtime_dependencies.sh` when distributions release or
reach end of support; the list is explicit, not automatically discovered. Update
this table and release documentation together.

The workflow uses Python 3.12 and PyInstaller directly on `ubuntu-22.04`, without
Docker. Its glibc 2.35 baseline is older than or equal to all targeted distributions.
One portable build supplies all seven native packages. Shared staging supplies the
same executable, desktop entry, icon and license; target-specific runtime names
cover Debian/Ubuntu's ALSA/GLib t64 transition and openSUSE's RPM naming.
RPM also computes automatic ELF dependencies and leaves frozen binaries unstripped.

Every package receives metadata/payload listing checks. The Ubuntu 22.04 DEB is
installed and launched with Xvfb; early exit, traceback or loader errors fail the
job. Surviving 30 seconds is only a startup smoke check. Other targets are not
individually installed or launched, so native compatibility still needs validation.
The portable ZIP requires the same system libraries as the native package.

To build on Ubuntu 22.04 with Python 3.12 and the locked build dependencies installed:

```sh
sudo apt-get update
source packaging/linux/runtime_dependencies.sh
sudo apt-get install -y binutils rpm xvfb xauth "${runtime_dependencies[@]}"
rustup toolchain install stable
uv sync --locked --group build
export CPGEN_VERSION=0.0.0
uv run python python/build_portable.py --zip
bash packaging/linux/build_all.sh
```

`build_portable.py` builds the native Radio Horizon worker with Cargo and starts the copy
inside the finished PyInstaller directory to verify its protocol before packaging continues.

Examples: `cpgen_debian-12_amd64.deb` and
`cpgen-opensuse-leap-16.0.x86_64.rpm` - no version in the file name (the package metadata
still carries it), so QUICKSTART can link `releases/latest/download/<name>`. The workflow names the common archive
`cpgen-linux-portable.zip`. Tags upload it and all seven packages directly to the
release; manual runs validate without publishing.
