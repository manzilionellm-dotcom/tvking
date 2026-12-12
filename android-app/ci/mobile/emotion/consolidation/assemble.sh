#!/usr/bin/env bash
# Assemble uniquement l'édition Emotion dans un arbre détaché et propre.
# Les fichiers générés ne remplacent jamais les sources des autres apps.
# Usage : assemble.sh <arbre mobile épinglé> <arbre reviewed épinglé>
set -euo pipefail
consolidation="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
recipe="$(cd "$consolidation/../.." && pwd)"
app_tree="$(cd "${1:?arbre mobile propre requis}" && pwd)"
reviewed_tree="$(cd "${2:?arbre reviewed propre requis}" && pwd)"
python3 - "$consolidation/recipe.json" "$app_tree" "$reviewed_tree" <<'PY'
import json, pathlib, subprocess, sys
config = json.loads(pathlib.Path(sys.argv[1]).read_text())
for path, key in ((sys.argv[2], 'sourceBase'), (sys.argv[3], 'reviewedBase')):
    sha = subprocess.check_output(['git', '-C', path, 'rev-parse', 'HEAD'], text=True).strip()
    if sha != config[key]:
        raise SystemExit('Base différente de la recette approuvée : ' + key)
    changes = subprocess.check_output(['git', '-C', path, 'status', '--porcelain'], text=True)
    if changes:
        raise SystemExit('Assemblage refusé sur un arbre déjà modifié')
PY
cd "$app_tree"
bash "$recipe/prepare-production-video.sh" "$reviewed_tree"
python3 "$recipe/prepare_novatube_video.py"
bash "$recipe/free/prepare-sources.sh"
bash "$recipe/emotion/prepare-emotion-review.sh" "$app_tree"
while IFS= read -r patch; do
  git apply --check "$recipe/$patch"
  git apply "$recipe/$patch"
done < <(python3 - "$consolidation/recipe.json" <<'PY'
import json, pathlib, sys
for patch in json.loads(pathlib.Path(sys.argv[1]).read_text())['patches']:
    print(patch)
PY
)
git diff --check
printf '%s\n' 'Sources Emotion assemblées. Aucun package officiel ni signature de production utilisés.'
