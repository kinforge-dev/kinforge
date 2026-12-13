# Third-party notices

## Universal Robots UR5e description

The UR5e images in the README and in [viewer.md](viewer.md) are rendered from
the `ur_description` package of the Universal Robots ROS 2 description
repository, <https://github.com/UniversalRobots/Universal_Robots_ROS2_Description>,
at commit `0eb1a861f7772fceb38510d90fa2f98ec668070c` (tag 4.4.1). Nothing from
that package is part of this repository or of the Kinforge distributions: the
meshes are downloaded when the images are regenerated and only the rendered
images are kept. This project is not endorsed by Universal Robots.

### Copyright holders

The package's `LICENSE` file at that commit carries no copyright line, so the
holders are taken from the package itself:

- Universal Robots A/S (file notices of 2023, 2025 and 2026, and the package
  maintainers `Felix Exner`, `Rune Søe-Knudsen` and `Universal Robots A/S`).
- FZI Forschungszentrum Informatik (file notice of 2022).
- The authors named in the package's `package.xml`: Nadia Hammoudeh Garcia,
  Kelsey Hawkins, G.A. vd. Hoorn, Lovro Ivanov, Mathias Ludtke, Wim Meeussen,
  Felix Messmer, Miguel Prada Sarasola, Denis Stogl, Andy Zelenak, Marvin Grosse
  Besselmann, Tristan Schnell and Vincenzo Di Pentima.

`package.xml` declares the package BSD-3-Clause. The meshes of the UR5e have no
licence file of their own, so that licence applies to them. Some other robots in
the same repository carry meshes under Universal Robots A/S' Terms and
Conditions for Use of Graphical Documentation; none of those is used here.

### Licence text

The text of the `LICENSE` file at the pinned commit, unchanged:

```text
Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

   * Redistributions of source code must retain the above copyright
     notice, this list of conditions and the following disclaimer.

   * Redistributions in binary form must reproduce the above copyright
     notice, this list of conditions and the following disclaimer in the
     documentation and/or other materials provided with the distribution.

   * Neither the name of the copyright holder nor the names of its
     contributors may be used to endorse or promote products derived from
     this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
```
