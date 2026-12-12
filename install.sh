#!/bin/bash
# One-command install of the All-Nighter desktop app on a Mac: gets the repo, runs ./setup, builds the app from the repo on this Mac and copies it into Applications. No sudo, nothing system-wide. Safe to run twice (it rebuilds and replaces the app). Guide: docs/desktop.md.
#   curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
#   bash install.sh [--dry] [--stop-after N] [--release REF] [--join CODE [--github LOGIN --person NAME]]    (from a clone)
#   bash install.sh --update [--dry]                                                                           (the app's updater: docs/releases.md)
# With no --release and no RELATE_REF it installs the newest release tag (vMAJOR.MINOR.PATCH) on the remote, detached; --release REF installs exactly that tag or commit, older or newer than what is already there.
# Run as a file from inside a git checkout of this project (and RELATE_DIR not set), it uses that checkout as it is: no download, no update. With --release REF it brings that checkout to REF first (fetch, detach), and stops when the checkout has changes of the person's own.
# --join CODE (from the owner of a team) installs, then joins that team: in the project folder you ran this from if it is one (an rj2 code: if it is a clone of the code's repo), else with no project.
# --update: the app's updater has already checked out the release in the kit folder; this only runs the steps after that (uv, Python and ./setup, Node, build, copy), reads no terminal, and ends with one line: UPDATE DONE <ref> <app path>.
# Environment: RELATE_REPO_URL, RELATE_REF, RELATE_DIR, RELATE_APPS_DIR; for tests only RELATE_NODE_DIST, RELATE_NODE_VERSION, RELATE_CLT_POLL, RELATE_INSTALL_TTY, RELATE_NO_BROWSER.
set -eu
set -o pipefail

REPO_URL="${RELATE_REPO_URL:-https://github.com/youjonathan/relate-hackathon.git}"
REF="${RELATE_REF:-}"   # a branch, tag or commit; empty means the newest release tag on the remote (main when it has none)
RELEASE_RE='^v[0-9]+\.[0-9]+\.[0-9]+$'
RELEASE_REF=""     # --release REF: exactly this tag or commit
UPDATE=0           # --update: the kit folder is already at the release; only the steps after getting the project
DIE_MARK=""        # in --update, a file the die line is written to, so the error handler does not add a second line
DIR="${RELATE_DIR:-$HOME/All-Nighter}"
OLD_DIR="$HOME/Relate"   # where earlier installs of this project went; their projects' hooks and lines point into it
LOCAL_CHECKOUT=0   # 1 when this file is run from inside a git checkout of the project and RELATE_DIR is not set
if [ -z "${RELATE_DIR:-}" ] && [ -f "${BASH_SOURCE[0]:-}" ]; then
    _here=$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd -P) || _here=""
    if [ -n "$_here" ] && [ -f "$_here/install.sh" ] && [ -f "$_here/setup" ] \
        && [ "$(git -C "$_here" rev-parse --show-toplevel 2>/dev/null || true)" = "$_here" ]; then
        DIR="$_here"
        LOCAL_CHECKOUT=1
    fi
fi
NODE_MIN_MAJOR=22                                 # the build needs Node 22.12 or newer
NODE_MIN_MINOR=12
NODE_DIST="${RELATE_NODE_DIST:-https://nodejs.org/dist}"
NODE_VERSION="${RELATE_NODE_VERSION:-v24.23.0}"   # a current Node.js 24 LTS release
CLT_POLL="${RELATE_CLT_POLL:-10}"                 # seconds between looks for the Command Line Tools
CLT_WAIT_MAX=1800                                 # give up after 30 minutes
MIN_MACOS_MAJOR=13
TOTAL_STEPS=9
DRY=0
STOP_AFTER=0
JOIN_CODE=""       # --join CODE: after the install, join the team the code is for
JOIN_GITHUB=""     # --github LOGIN: the GitHub login of the person joining
JOIN_PERSON=""     # --person NAME: the name the team knows that person by
START_DIR="$PWD"   # the folder the line was run from, remembered before anything changes folder
STEP=0
STEP_NAME=""
START_TIME=$(date +%s)
export DO_NOT_TRACK=1

die() {
    echo "Stopped: $*" >&2
    [ -z "$DIE_MARK" ] || echo "$*" >"$DIE_MARK"
    exit 1
}
say() { echo "$*"; }
step() {   # step "what happens", printed before it runs
    STEP=$((STEP + 1))
    STEP_NAME="$1"
    say ""
    say "Step $STEP of $TOTAL_STEPS ($(elapsed) s so far): $1"
}
dry_skip() { [ "$DRY" = 1 ] && { say "  (dry run: not done)"; return 0; }; return 1; }
elapsed() { echo $(( $(date +%s) - START_TIME )); }
stop_here() {   # --stop-after N: for tests and for trying the first steps without the build
    if [ "$STOP_AFTER" -gt 0 ] && [ "$STEP" -ge "$STOP_AFTER" ]; then
        say ""
        say "Stopped after step $STEP as asked (--stop-after). Total time: $(elapsed) s."
        exit 0
    fi
}
on_error() {
    if [ "$UPDATE" = 1 ]; then
        [ -s "$DIE_MARK" ] || echo "Stopped: step $STEP of $TOTAL_STEPS ($STEP_NAME) failed; the lines above say why." >&2
        return 0
    fi
    echo "" >&2
    echo "Something went wrong during step $STEP ($STEP_NAME). Read the lines above, fix what they say, then paste the same line again: it picks up where things are already done." >&2
}

print_help() {
    cat <<'HELP'
One-command install of the All-Nighter desktop app on a Mac.
  curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
  bash install.sh [--dry] [--stop-after N] [--release REF] [--join CODE [--github LOGIN --person NAME]]    (from a clone)
  bash install.sh --update [--dry]    (the app's updater: docs/releases.md)
It installs the newest release, or main when there is none. Guide: docs/desktop.md.
HELP
}

normalize_url() { printf '%s' "$1" | sed -e 's#/*$##' -e 's#\.git$##'; }

# --- 1 -----------------------------------------------------------------------
check_mac() {
    [ "$(uname -s)" = Darwin ] || die "this installer is for a Mac. Windows has its own install line (docs/windows.md); Linux uses git clone, ./setup and ./try (README, Setup and run)."
    case "$(uname -m)" in
        arm64 | x86_64) ;;
        *) die "this Mac has a processor ($(uname -m)) the installer does not know. Use ./setup and ./try from a clone instead (README, Setup and run)." ;;
    esac
    local major
    major=$(sw_vers -productVersion | cut -d. -f1)
    [ "$major" -ge "$MIN_MACOS_MAJOR" ] || die "this Mac runs macOS $major; the installer needs macOS $MIN_MACOS_MAJOR or newer (it was only run on macOS 26.6.2). Update macOS in System Settings, then paste the line again."
    say "  This is a Mac ($(uname -m)) running macOS $(sw_vers -productVersion)."
    local minor
    minor=$(sw_vers -productVersion | cut -d. -f2)
    minor=${minor:-0}
    if [ "$major" -eq 13 ] && [ "$minor" -lt 5 ] && ! node_ok node; then
        die "this Mac runs macOS $(sw_vers -productVersion), and the Node.js the build downloads needs macOS 13.5 or newer. Update macOS in System Settings, or install Node.js 22.12 or newer yourself from nodejs.org, then paste the line again."
    fi
}

# --- 2 -----------------------------------------------------------------------
git_works() { xcode-select -p >/dev/null 2>&1 && git --version >/dev/null 2>&1; }
ensure_git() {
    if git_works; then say "  git is already on this Mac."; return 0; fi
    say "  git is missing. A window from macOS will open: click Install, then Agree. It takes several minutes; this script waits for it (up to 30 minutes)."
    xcode-select --install >/dev/null 2>&1 || true
    local waited=0
    while ! git_works; do
        [ "$waited" -lt "$CLT_WAIT_MAX" ] || die "git still is not installed after 30 minutes. Finish the macOS window (click Install, then Agree), then paste the line again."
        sleep "$CLT_POLL"
        waited=$((waited + CLT_POLL))
    done
    say "  git is installed."
}

# --- 3 -----------------------------------------------------------------------
# A git worktree of the project (or a folder whose .venv or .tools is a link) shares those folders with another checkout, so it is not built.
refuse_linked_checkout() {
    [ -d "$DIR/.git" ] || [ -f "$DIR/.git" ] || return 0
    local gd cd
    gd=$(git -C "$DIR" rev-parse --absolute-git-dir 2>/dev/null || true)
    cd=$(git -C "$DIR" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
    if { [ -n "$gd" ] && [ -n "$cd" ] && [ "$gd" != "$cd" ]; } || [ -L "$DIR/.venv" ] || [ -L "$DIR/.tools" ]; then
        die "$DIR is a git worktree, or its .venv or .tools is a link to another folder, so it was not built (it would write into that other folder). Run install.sh from a normal clone, or set RELATE_DIR to a new folder."
    fi
}
# link_old_install: with the default folder (RELATE_DIR unset, not run from a checkout) and no ~/All-Nighter yet, an earlier install of
# this project in ~/Relate stays where it is: ~/All-Nighter becomes a link to it. ~/Relate is never moved or deleted.
link_old_install() {
    [ -z "${RELATE_DIR:-}" ] && [ "$LOCAL_CHECKOUT" = 0 ] || return 0
    [ ! -e "$DIR" ] && [ ! -L "$DIR" ] || return 0
    [ -d "$OLD_DIR/.git" ] || return 0
    local origin
    origin=$(git -C "$OLD_DIR" remote get-url origin 2>/dev/null || true)
    [ -n "$origin" ] && [ "$(normalize_url "$origin")" = "$(normalize_url "$REPO_URL")" ] || return 0
    ln -s "$OLD_DIR" "$DIR" || die "could not make $DIR a link to $OLD_DIR."
    say "  Your earlier install in $OLD_DIR stays where it is; $DIR now points to it."   # stand-in words (picks page)
}
ensure_repo() {
    link_old_install
    refuse_linked_checkout
    if [ "$LOCAL_CHECKOUT" = 1 ]; then
        if [ -n "$RELEASE_REF" ]; then
            [ -z "$(git -C "$DIR" status --porcelain --untracked-files=no)" ] \
                || die "the project in $DIR has changes of your own, so it was not moved to $RELEASE_REF. Save or undo them (git -C $DIR status shows them), then paste the line again."
            say "  Bringing the project you ran this from ($DIR) to $RELEASE_REF."
            git -C "$DIR" fetch --quiet --tags origin || die "could not fetch updates from $(git -C "$DIR" remote get-url origin 2>/dev/null || echo origin). Check the internet connection, then paste the line again."
            checkout_wanted
            return 0
        fi
        say "  Using the project you ran this from ($DIR) as it is: nothing is downloaded or updated (to update it, run git pull in it yourself, or run this with --release followed by a version)."
        if [ -n "$(git -C "$DIR" status --porcelain --untracked-files=no)" ]; then
            say "  It has changes of your own; they are built as they are."
        fi
        say "  Project is at $(git -C "$DIR" rev-parse --short HEAD)."
        return 0
    fi
    if [ ! -e "$DIR" ]; then
        say "  Downloading the project into $DIR"
        git clone --quiet "$REPO_URL" "$DIR" || die "could not download $REPO_URL. Check the internet connection, then paste the line again."
    elif [ -d "$DIR/.git" ]; then
        local origin
        origin=$(git -C "$DIR" remote get-url origin 2>/dev/null || true)
        [ -n "$origin" ] && [ "$(normalize_url "$origin")" = "$(normalize_url "$REPO_URL")" ] \
            || die "the folder $DIR already exists and is not this project (its origin is '${origin:-none}'). Move it away or set RELATE_DIR to another folder."
        [ -z "$(git -C "$DIR" status --porcelain --untracked-files=no)" ] \
            || die "the project in $DIR has changes of your own, so it was not updated. Save or undo them (git -C $DIR status shows them), then paste the line again."
        say "  The project is already in $DIR; updating it."
        git -C "$DIR" fetch --quiet --tags origin || die "could not fetch updates from $REPO_URL. Check the internet connection, then paste the line again."
    else
        die "the folder $DIR already exists and is not this project. Move it away or set RELATE_DIR to another folder."
    fi
    checkout_wanted
}

# newest_local_tag: the highest release tag (vMAJOR.MINOR.PATCH) in $DIR, ordered as version numbers; empty when there is none.
newest_local_tag() {
    { git -C "$DIR" tag --list 'v*' | grep -E "$RELEASE_RE" | sort -t. -k1.2,1n -k2,2n -k3,3n | tail -n 1; } || true
}
# checkout_wanted: --release REF puts exactly that tag or commit in place, detached, older or newer than where $DIR is. RELATE_REF
# is a branch (brought up to date, fast-forward only), tag or commit. With neither, the newest release tag, else main.
checkout_wanted() {
    local want="$RELEASE_REF" tag
    if [ -z "$want" ] && [ -n "$REF" ]; then
        if git -C "$DIR" rev-parse -q --verify "refs/remotes/origin/$REF" >/dev/null; then
            git -C "$DIR" checkout --quiet "$REF" 2>/dev/null || git -C "$DIR" checkout --quiet -b "$REF" "origin/$REF"
            git -C "$DIR" merge --quiet --ff-only "origin/$REF" || die "$DIR has its own work on '$REF' that cannot simply be brought up to date. Move the folder away or set RELATE_DIR to another folder."
            say "  Project is at $(git -C "$DIR" rev-parse --short HEAD) ($REF)."
            return 0
        fi
        want="$REF"
    fi
    if [ -z "$want" ]; then
        tag=$(newest_local_tag)
        if [ -n "$tag" ]; then
            want="$tag"
        else
            say "  The project has no release yet, so main is installed."   # stand-in words (picks page)
            git -C "$DIR" checkout --quiet main 2>/dev/null || git -C "$DIR" checkout --quiet -b main origin/main \
                || die "the project has no version called 'main'."
            git -C "$DIR" merge --quiet --ff-only origin/main || die "$DIR has its own work on 'main' that cannot simply be brought up to date. Move the folder away or set RELATE_DIR to another folder."
            say "  Project is at $(git -C "$DIR" rev-parse --short HEAD) (main)."
            return 0
        fi
    fi
    if git -C "$DIR" rev-parse -q --verify "refs/tags/$want^{commit}" >/dev/null; then
        git -C "$DIR" checkout --quiet --detach "refs/tags/$want^{commit}"
    elif [[ "$want" =~ ^[0-9a-fA-F]{4,40}$ ]] && git -C "$DIR" rev-parse -q --verify "$want^{commit}" >/dev/null; then
        git -C "$DIR" checkout --quiet --detach "$want^{commit}"
    elif [[ "$want" =~ ^[0-9a-fA-F]{40}$ ]] && git -C "$DIR" fetch --quiet origin "$want" 2>/dev/null; then
        git -C "$DIR" checkout --quiet --detach FETCH_HEAD
    else
        die "the project has no release or version called '$want'."   # stand-in words (picks page)
    fi
    say "  Project is at $(git -C "$DIR" rev-parse --short HEAD) ($want)."
}

# --- 4 -----------------------------------------------------------------------
uv_log() { mkdir -p "$DIR/.tools"; echo "$DIR/.tools/uv.log"; }
ensure_uv() {
    export PATH="$HOME/.local/bin:$PATH"
    export UV_CACHE_DIR="$DIR/.tools/uv-cache"
    if command -v uv >/dev/null 2>&1; then say "  uv is already there ($(command -v uv))."; return 0; fi
    say "  Installing uv (a small tool that fetches Python) into $HOME/.local/bin"
    local log
    log=$(uv_log)
    curl -LsSf https://astral.sh/uv/install.sh | UV_NO_MODIFY_PATH=1 sh >"$log" 2>&1 \
        || die "could not install uv. Check the internet connection, then paste the line again. What uv's installer said is in $log."
    command -v uv >/dev/null 2>&1 || die "uv was installed but cannot be found in $HOME/.local/bin."
}

# --- 5 -----------------------------------------------------------------------
ensure_python_and_setup() {
    say "  Getting Python 3.12 (uv keeps its own copy; nothing else on this Mac changes)."
    export UV_CACHE_DIR="$DIR/.tools/uv-cache"
    local log
    log=$(uv_log)
    uv python install 3.12 >>"$log" 2>&1 </dev/null || die "uv could not download Python 3.12. Check the internet connection, then paste the line again. What uv said is in $log."
    say "  Running ./setup in $DIR (the project's packages and the Relate database program)."
    (cd "$DIR" && ./setup </dev/null) || die "./setup failed; the lines above say why. Paste the line again once that is fixed."
}

# --- 6 -----------------------------------------------------------------------
node_arch() { case "$(uname -m)" in arm64) echo arm64 ;; *) echo x64 ;; esac; }

# node_ok NODE: 0 when it is Node 22.12 or newer.
node_ok() {
    local v major minor
    v=$("$1" -v 2>/dev/null) || return 1
    v=${v#v}
    major=${v%%.*}
    minor=${v#*.}
    minor=${minor%%.*}
    case "$major$minor" in *[!0-9]* | "") return 1 ;; esac
    [ "$major" -gt "$NODE_MIN_MAJOR" ] || { [ "$major" -eq "$NODE_MIN_MAJOR" ] && [ "$minor" -ge "$NODE_MIN_MINOR" ]; }
}

# Prints the folder holding the node to use for the build (empty if the one on the PATH is Node 22.12 or newer).
ensure_node() {
    if command -v node >/dev/null 2>&1 && node_ok node && command -v npm >/dev/null 2>&1; then
        say "  Node $(node -v) is already on this Mac; using it." >&2
        return 0
    fi
    local name tools="$DIR/.tools/node"
    name="node-$NODE_VERSION-darwin-$(node_arch)"
    if [ -x "$tools/$name/bin/node" ]; then
        say "  Node $NODE_VERSION is already in $tools; using it." >&2
        echo "$tools/$name/bin"
        return 0
    fi
    say "  Downloading Node.js $NODE_VERSION (used only to build the app; nothing system-wide)." >&2
    local made_tools=0 made_dot=0
    [ -d "$tools" ] || made_tools=1
    [ -d "$DIR/.tools" ] || made_dot=1
    mkdir -p "$tools"
    local tmp
    tmp=$(mktemp -d "$tools/.download.XXXXXX")
    local ok=0
    node_fetch_and_unpack "$name" "$tmp" "$tools" >&2 && ok=1
    rm -rf "$tmp"
    if [ "$ok" = 0 ]; then
        [ "$made_tools" = 1 ] && rmdir "$tools" 2>/dev/null || true
        [ "$made_dot" = 1 ] && rmdir "$DIR/.tools" 2>/dev/null || true
        exit 1
    fi
    echo "$tools/$name/bin"
}

node_fetch_and_unpack() {   # name tmp tools
    local name="$1" tmp="$2" tools="$3"
    curl -fsSL --retry 3 --max-time 900 -o "$tmp/$name.tar.gz" "$NODE_DIST/$NODE_VERSION/$name.tar.gz" \
        || { echo "Stopped: could not download Node.js from $NODE_DIST. Check the internet connection, then paste the line again."; return 1; }
    curl -fsSL --retry 3 --max-time 60 -o "$tmp/SHASUMS256.txt" "$NODE_DIST/$NODE_VERSION/SHASUMS256.txt" \
        || { echo "Stopped: could not download Node.js's list of checksums from $NODE_DIST."; return 1; }
    local want got
    want=$(awk -v f="$name.tar.gz" '$2 == f { print $1 }' "$tmp/SHASUMS256.txt")
    [ -n "$want" ] || { echo "Stopped: Node's checksum list has no line for $name.tar.gz."; return 1; }
    got=$(shasum -a 256 "$tmp/$name.tar.gz" | cut -d' ' -f1)
    if [ "$want" != "$got" ]; then
        echo "Stopped: the downloaded Node.js does not match its published checksum, so it was deleted and nothing was unpacked. Paste the line again; if it repeats, stop and tell whoever sent you this."
        return 1
    fi
    mkdir "$tmp/unpack"
    tar -xzf "$tmp/$name.tar.gz" -C "$tmp/unpack" || { echo "Stopped: could not unpack Node.js."; return 1; }
    [ -x "$tmp/unpack/$name/bin/node" ] || { echo "Stopped: the Node.js download did not hold $name/bin/node."; return 1; }
    mv "$tmp/unpack/$name" "$tools/$name"
    echo "  Checked Node.js against its published checksum and unpacked it in $tools/$name."
}

# --- 7 -----------------------------------------------------------------------
# build_app NODE_BIN_DIR (may be empty); prints the path of the built app on its last line.
build_app() {
    local nodebin="$1"
    [ -f "$DIR/desktop/package.json" ] || die "this version of the project ($REF) has no desktop app in it yet (no desktop/ folder). Nothing was built."
    [ -z "$nodebin" ] || export PATH="$nodebin:$PATH"
    rm -rf "$DIR/desktop/out"
    mkdir -p "$DIR/.tools"
    export npm_config_cache="$DIR/.tools/npm-cache"
    export electron_config_cache="$DIR/.tools/electron-cache"
    say "  Fetching the app's building blocks (npm ci); this is the slow part." >&2
    (cd "$DIR" && npm --prefix desktop ci </dev/null) >&2 || die "npm ci failed; the lines above say why. Paste the line again once that is fixed."
    say "  Building the app (npm run build)." >&2
    (cd "$DIR" && npm --prefix desktop run build </dev/null) >&2 || die "the build failed; the lines above say why."
    local apps=() a
    for a in "$DIR"/desktop/out/*.app; do [ -d "$a" ] && apps+=("$a"); done
    [ "${#apps[@]}" -eq 1 ] || die "the build should leave exactly one app in $DIR/desktop/out but left ${#apps[@]}."
    echo "${apps[0]}"
}

# --- 8 -----------------------------------------------------------------------
bundle_id() { /usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$1/Contents/Info.plist" 2>/dev/null || true; }
apps_dir() {
    if [ -n "${RELATE_APPS_DIR:-}" ]; then echo "$RELATE_APPS_DIR"
    elif [ -w /Applications ]; then echo /Applications
    else echo "$HOME/Applications"
    fi
}
# install_app BUILT_APP: copies it into the apps folder; replaces an app of the same name only if its bundle id is ours, and removes our own app of the earlier name (the bundle id's <name>.app). Prints the new path.
install_app() {
    local built="$1" name dest dir newid oldid
    name=$(basename "$built")
    dir=$(apps_dir)
    mkdir -p "$dir"
    dest="$dir/$name"
    newid=$(bundle_id "$built")
    case "$newid" in local.*.desktop) ;; *) die "the built app's bundle id is '${newid:-missing}', not one of ours (local.<name>.desktop)." ;; esac
    if [ -e "$dest" ]; then
        oldid=$(bundle_id "$dest")
        [ "$oldid" = "$newid" ] || die "$dest already exists and is a different app (bundle id '${oldid:-none}', ours is $newid), so it was left alone. Move it away, or set RELATE_APPS_DIR to another folder."
    fi
    rm -rf "$dest.installing"
    ditto "$built" "$dest.installing" || { rm -rf "$dest.installing"; die "could not copy the app into $dir."; }
    rm -rf "$dest"
    mv "$dest.installing" "$dest"
    # our own app under its earlier name (same bundle id, local.<name>.desktop) is removed, so there are not two apps
    local oldname old
    oldname=${newid#local.}; oldname=${oldname%.desktop}
    old="$dir/$oldname.app"
    if [ "$old" != "$dest" ] && [ -d "$old" ] && [ "$(bundle_id "$old")" = "$newid" ]; then rm -rf "$old"; fi
    echo "$dest"
}

# --- 10 (only with --join) ---------------------------------------------------
# stand-in words (picks page): every line the join step says below and in main() for --join
JOIN_STEP_TEXT="Joining the team (in the project folder you ran this from if it is one, else with no project)."   # stand-in words (picks page)
JOIN_SIGN_IN_TEXT="Open the app and sign in with GitHub as"   # stand-in words (picks page)
JOIN_STOPPED_TEXT="Joining stopped. Read the line above, fix what it says, then paste the same line again: it carries on from here."   # stand-in words (picks page)

# stand-in words (picks page): the Stopped: lines below
check_join_options() {
    [ -n "$JOIN_CODE" ] || [ -z "$JOIN_GITHUB$JOIN_PERSON" ] || die "--github and --person only go with --join."
    [ -n "$JOIN_CODE" ] || return 0
    { [[ "$JOIN_CODE" =~ ^rj1\.[A-Za-z0-9._-]+$ ]] || [[ "$JOIN_CODE" =~ ^rj2\.[A-Za-z0-9._:-]+$ ]]; } \
        || die "the --join code should start with rj1. or rj2. and hold only letters, digits, dots, underscores, hyphens and (after rj2.) colons."
    [ -n "$JOIN_GITHUB" ] || [ -z "$JOIN_PERSON" ] || die "--person goes with --github (both or neither)."
    [ -z "$JOIN_GITHUB" ] || [ -n "$JOIN_PERSON" ] || die "--github goes with --person (both or neither)."
    if [ -n "$JOIN_GITHUB" ]; then
        { [ "${#JOIN_GITHUB}" -le 39 ] && [[ "$JOIN_GITHUB" =~ ^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$ ]]; } \
            || die "the --github login should be 1 to 39 letters, digits and single hyphens."
        [[ "$JOIN_PERSON" =~ ^[a-z][a-z0-9-]*$ ]] || die "the --person name should be lowercase letters, digits and hyphens, starting with a letter."
    fi
    TOTAL_STEPS=10
}

# code_repo_key CODE: for an rj2 code, the owner/repo the code carries (lowercase, no .git), read from the code's repo address (the
# last part of its fifth field, base64url); empty for any other code. repo_key_of ADDRESS: the same two names of a git address.
repo_key_of() {
    local a="${1%/}"; a="${a%.git}"; a="${a%/}"
    a=$(printf '%s' "$a" | tr '[:upper:]' '[:lower:]')
    [[ "$a" == */*/* || "$a" =~ ^[^/]+:[^/]+/[^/]+$ ]] || return 0
    printf '%s' "$a" | awk -F'[/:]' '{ print $(NF-1) "/" $NF }'
}
code_repo_key() {
    local part where
    [[ "$1" == rj2.* ]] || return 0
    part=$(printf '%s' "$1" | cut -d. -f5)
    where="${part##*:git:}"
    [ "$where" != "$part" ] && [ -n "$where" ] || return 0
    where=$(printf '%s' "$where" | tr '_-' '/+')
    while [ $(( ${#where} % 4 )) -ne 0 ]; do where="$where="; done
    repo_key_of "$(printf '%s' "$where" | { base64 -D 2>/dev/null || base64 -d 2>/dev/null; })"
}

# join_team [APP]: runs "$DIR/join" for the team, in the project folder this line was run from when that is a project (a git repo
# other than the kit itself; for an rj2 code, a clone of the code's repo), else with --no-project. Its input is the terminal when one can be opened. Returns join's own status.
join_team() {
    local app="${1:-}" tty="${RELATE_INSTALL_TTY:-/dev/tty}" top workdir="$START_DIR" args=("$JOIN_CODE")
    top=$(git -C "$START_DIR" rev-parse --show-toplevel 2>/dev/null || true)
    local repo_key origin_key
    repo_key=$(code_repo_key "$JOIN_CODE")
    origin_key=$([ -z "$top" ] || repo_key_of "$(git -C "$top" remote get-url origin 2>/dev/null || true)")
    if [ -n "$top" ] && [ "$(cd "$top" && pwd -P)" != "$(cd "$DIR" && pwd -P)" ] \
            && { [ -z "$repo_key" ] || [ "$repo_key" = "$origin_key" ]; }; then   # an rj2 code: only a clone of the code's repo
        workdir="$top"
    else
        args+=(--no-project)
    fi
    [ -z "$JOIN_GITHUB" ] || args+=(--github "$JOIN_GITHUB" --person "$JOIN_PERSON")
    if [ -n "$JOIN_GITHUB" ]; then
        say "  $JOIN_SIGN_IN_TEXT $JOIN_GITHUB first."
        if [ -n "$app" ] && [ "$DRY" != 1 ] && [ "${RELATE_NO_BROWSER:-0}" != 1 ]; then open "$app" || true; fi
    fi
    if ( exec 3<"$tty" ) 2>/dev/null; then
        (cd "$workdir" && "$DIR/join" "${args[@]}" <"$tty")
    else
        (cd "$workdir" && "$DIR/join" "${args[@]}")
    fi
}

# --- --update ----------------------------------------------------------------
# ref_at_checkout: the release tag exactly at the kit's checkout (the highest when several), else the full commit id.
ref_at_checkout() {
    local tag
    tag=$({ git -C "$DIR" tag --points-at HEAD | grep -E "$RELEASE_RE" | sort -t. -k1.2,1n -k2,2n -k3,3n | tail -n 1; } || true)
    if [ -n "$tag" ]; then echo "$tag"; else git -C "$DIR" rev-parse HEAD; fi
}
# update_main: the app's updater has put the kit folder at the release; this runs the steps after getting the project. Never clones or
# fetches, never opens the app, never reads a terminal; its last line on stdout is UPDATE DONE <ref> <app path>.
update_main() {
    trap on_error ERR
    exec </dev/null
    [ "$DRY" = 1 ] && say "Dry run: every step is listed, nothing is done."
    if [ "$DRY" != 1 ]; then
        { [ -d "$DIR/.git" ] || [ -f "$DIR/.git" ]; } && [ -f "$DIR/setup" ] || die "$DIR is not the project's folder, so there is nothing to update."
        refuse_linked_checkout
    fi
    step "Checking uv (a small tool that fetches Python) is installed."
    if ! dry_skip; then ensure_uv; fi
    step "Getting Python 3.12 and running ./setup."
    if ! dry_skip; then ensure_python_and_setup; fi
    step "Checking Node.js 22.12 or newer is available for the build (downloading it into $DIR/.tools/node if not)."
    local nodebin=""
    if ! dry_skip; then nodebin=$(ensure_node); fi
    step "Building the app (about 20 seconds on a fast connection, more on a slow one; no window or password appears)."
    local built=""
    if ! dry_skip; then built=$(build_app "$nodebin" | tail -n 1); fi
    step "Copying the app into Applications (an app of ours with the same name, or the earlier name, is replaced)."   # stand-in words (picks page)
    if [ "$DRY" = 1 ]; then
        say "  (dry run: nothing was changed.)"
        return 0
    fi
    local installed
    installed=$(install_app "$built")
    say "UPDATE DONE $(ref_at_checkout) $installed"
}

# --- main --------------------------------------------------------------------
main() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --dry) DRY=1 ;;
            --update) UPDATE=1 ;;
            --release) [ $# -ge 2 ] && [ -n "$2" ] || die "--release needs a release (like v1.0.0) or a commit."; RELEASE_REF="$2"; shift ;;
            --release=*) RELEASE_REF="${1#--release=}"; [ -n "$RELEASE_REF" ] || die "--release needs a release (like v1.0.0) or a commit." ;;
            --stop-after) shift; STOP_AFTER="${1:-0}" ;;
            # stand-in words (picks page): the Stopped: lines of the --join, --github and --person options
            --join) [ $# -ge 2 ] || die "--join needs a code."; JOIN_CODE="$2"; shift ;;
            --join=*) JOIN_CODE="${1#--join=}"; [ -n "$JOIN_CODE" ] || die "--join needs a code." ;;
            --github) [ $# -ge 2 ] || die "--github needs a GitHub login."; JOIN_GITHUB="$2"; shift ;;
            --github=*) JOIN_GITHUB="${1#--github=}"; [ -n "$JOIN_GITHUB" ] || die "--github needs a GitHub login." ;;
            --person) [ $# -ge 2 ] || die "--person needs a name."; JOIN_PERSON="$2"; shift ;;
            --person=*) JOIN_PERSON="${1#--person=}"; [ -n "$JOIN_PERSON" ] || die "--person needs a name." ;;
            -h | --help) print_help; exit 0 ;;
            *) die "unknown option $1" ;;
        esac
        shift
    done
    check_join_options
    if [ "$UPDATE" = 1 ]; then
        [ -z "$JOIN_CODE$JOIN_GITHUB$JOIN_PERSON$RELEASE_REF$REF" ] && [ "$STOP_AFTER" = 0 ] || die "--update goes with no other option but --dry."
        TOTAL_STEPS=5
        DIE_MARK=$(mktemp "${TMPDIR:-/tmp}/relate-update.XXXXXX")
        trap 'rm -f "$DIE_MARK"' EXIT
        update_main
        return 0
    fi
    trap on_error ERR
    [ "$DRY" = 1 ] && say "Dry run: every step is listed, nothing is done."

    step "Checking this is a Mac that can run the app."
    if ! dry_skip; then check_mac; fi
    stop_here
    step "Checking git is installed (macOS may open a window: click Install, then Agree)."
    if ! dry_skip; then ensure_git; fi
    stop_here
    step "Getting the project into $DIR (or updating it; a project you ran this from is used as it is)."
    if ! dry_skip; then ensure_repo; fi
    stop_here
    step "Checking uv (a small tool that fetches Python) is installed."
    if ! dry_skip; then ensure_uv; fi
    stop_here
    step "Getting Python 3.12 and running ./setup."
    if ! dry_skip; then ensure_python_and_setup; fi
    stop_here
    step "Checking Node.js 22.12 or newer is available for the build (downloading it into $DIR/.tools/node if not)."
    local nodebin=""
    if ! dry_skip; then nodebin=$(ensure_node); fi
    stop_here
    step "Building the app (about 20 seconds on a fast connection, more on a slow one; no window or password appears)."
    local built=""
    if ! dry_skip; then built=$(build_app "$nodebin" | tail -n 1); fi
    stop_here
    step "Copying the app into Applications (an app of ours with the same name, or the earlier name, is replaced)."   # stand-in words (picks page)
    local installed=""
    if ! dry_skip; then installed=$(install_app "$built"); fi
    stop_here
    step "Done."
    if [ "$DRY" = 1 ]; then
        say "  (dry run: nothing was changed.)"
    else
        say "  The app is at $installed."
        say "  macOS will not warn about it, because it was built on this Mac, not downloaded."
        # stand-in words (picks page)
        if [ "${RELATE_NO_BROWSER:-0}" != 1 ]; then say "  Opening the app now."; else say "  Open it from Applications."; fi
        say "  Total time: $(elapsed) s."
    fi
    if [ -n "$JOIN_CODE" ]; then
        stop_here
        step "$JOIN_STEP_TEXT"
        if ! dry_skip; then
            if ! join_team "$installed"; then
                echo "" >&2
                echo "$JOIN_STOPPED_TEXT" >&2
                exit 1
            fi
        fi
        stop_here
    fi
    # the installer ends by opening the app (join_team already opened it for a join that signs in with GitHub)
    if [ "$DRY" != 1 ] && [ "${RELATE_NO_BROWSER:-0}" != 1 ] && [ -n "$installed" ] && ! { [ -n "$JOIN_CODE" ] && [ -n "$JOIN_GITHUB" ]; }; then
        open "$installed" || true
    fi
}

if [ "${RELATE_INSTALL_LIB:-0}" != 1 ]; then main "$@"; exit $?; fi
