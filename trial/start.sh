#!/usr/bin/env bash
# Makes one folder for one agent: ./start.sh with|without <folder>
# The folder has no remote and no history after the starting commit, so later solutions can't be read from it.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
case "$1" in
  without) commit=068cb971d3ccadbcf3ba03666cdaca7aa01ce922 ;;
  with) commit=$(git -C "$here" log --format=%H -1 --grep='^Add guardlint to pre-commit') ;;
  *) echo "with or without?" >&2; exit 2 ;;
esac
folder=$2
git init -q -b work "$folder"
cd "$folder"
git fetch -q --no-tags "$(git -C "$here" rev-parse --show-toplevel)" "$commit"
git reset -q --hard FETCH_HEAD
rm .git/FETCH_HEAD
git config user.name agent
git config user.email agent@example.invalid
git update-ref refs/start HEAD
uv venv -q -p 3.12 .venv
uv pip install -q -p .venv/bin/python -e '.[test]' pre-commit
.venv/bin/pre-commit install --install-hooks > /dev/null

# keep what each commit attempt looked like, and what the checks said
mkdir .git/attempts
mv .git/hooks/pre-commit .git/hooks/checks
cat > .git/hooks/pre-commit <<'HOOK'
#!/usr/bin/env bash
attempt=.git/attempts/$(printf %03d "$(find .git/attempts -name "*.patch" | wc -l)")
git diff --cached --binary > "$attempt.patch"
.git/hooks/checks "$@" 2>&1 | tee "$attempt.txt"
status=${PIPESTATUS[0]}
echo "$status" > "$attempt.status"
git write-tree > "$attempt.tree"
exit "$status"
HOOK
chmod +x .git/hooks/pre-commit
echo "$folder: $1 guardlint, at $(git rev-parse --short HEAD)"
