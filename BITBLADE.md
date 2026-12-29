# Fork notes

Fork of [WebODM](https://github.com/WebODM/WebODM), run by Bitblade. It is not an official WebODM build. License: AGPL v3, as upstream.

Branch `bitblade` = upstream tag plus the changes below. `master` mirrors upstream.

| Change | Why |
|---|---|
| Django 5.2.20, dnspython 2.9.2 | known vulnerabilities in 5.2.18 and 2.9.1 |
| Ubuntu packages are upgraded at build time | fixes that are newer than the base image |
| Node.js 22 instead of 20 | 20 no longer gets security updates |
| `WO_NXT_MAX_MEMORY_MB` limits the build of the multiresolution model | large models need more than 7 GB and took the whole worker down; the viewer then uses the GLB model |
| `app/scripts/glb_safe.py` replaces `glbopti.js` | viewer models are downscaled without loading all textures into memory |
| Viewer model is built by the worker when a task completes | the web server only serves it |
| Console of a duplicated or restarted task starts empty and separate | output was missing or written to the original task |
| `db/convert-postgis-columns.sql` | 3.x to 4.x with an external PostgreSQL |

## Update to a new upstream release

1. `git fetch upstream --tags && git merge vX.Y.Z` on `bitblade`
2. Check `requirements.txt` for fixes, raise `IMAGE_TAG` in `.github/workflows/bitblade-image.yml`
3. Push: the workflow builds the image, runs the tests, scans it and exports it as an artifact
