#!/bin/sh
# Publish site/ to eng.ballerine.com, the Cloudflare Pages project "pointe-site". Everything in site/ is served, so
# this script lives in tools/. site/index.html is the Ballerine Engineering hub at /, site/pointe/ is Pointe's page at
# /pointe/, and the standalone installer is served from the repository's install.sh at /pointe/install.sh.
# Needs `npx wrangler login` with access to that project.
#
#   tools/deploy_site.sh            production (branch main): only after a maintainer has seen a preview
#   tools/deploy_site.sh <branch>   a preview, at the URL wrangler prints
#   --roadmap                       first, read the roadmap issues' votes again (tools/roadmap.py, needs `gh` signed in)
#                                   and rewrite ROADMAP.md and site/pointe/roadmap/; commit both after a production deploy
set -eu
cd "$(dirname "$0")/.."
if [ "${1:-}" = "--roadmap" ]; then shift; python3 tools/roadmap.py; fi
python3 tools/site_version.py  # the version on the pages is the plugin manifest's (tests/test_site.py)
python3 tools/apps_status.py  # the app cards follow site/pointe/apps.json (tests/test_site_apps.py)
cp install.sh site/pointe/install.sh  # served at /pointe/install.sh; the repository's copy is the one (.gitignore)
uv run --locked python tools/build_docs.py --check  # the docs pages are what docs/ says (tests/test_docs_site.py)
exec npx -y wrangler@4.166.0 pages deploy site --project-name pointe-site --branch "${1:-main}" --commit-dirty=true
