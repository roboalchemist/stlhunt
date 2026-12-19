# stlhunt CLI Reference (generated)

Generated with `make docs-gen`. See `docs/config.md` for configuration.

## ``

```text

Usage: stlhunt [OPTIONS] COMMAND [ARGS]...

  stlhunt — Search, download, and visualize 3D printing files.

  Searches 29 sources: 22 marketplace/gallery/dataset platforms and 7 open CAD
  repositories, plus bulk-fetching 84 open-license CAD, ECAD,
  robotics/simulation, and research datasets with `stlhunt bulk`. Downloads
  STL/CAD files and images, renders isometric PNG views, generates image
  galleries, and assesses model fit with Claude Vision AI.

  Environment Variables:   STLHUNT_* key       Source credentials/config (see
  docs/config.md)   ANTHROPIC_API_KEY   Required for `stlhunt assess`
  NO_COLOR            Disable colored output when set

  Files:   ~/.config/stlhunt/config.json   Configuration (mode 0600)
  ~/.config/stlhunt/cookies.json  Unified cookie jar (mode 0600)

  Exit Status:   0  Success   1  User error (bad ref, missing credentials, not
  found)   2  Usage error (invalid flag/value/arguments)   3  System error
  (network, filesystem, missing runtime dependency)

  Examples:   stlhunt search "wall mount" --limit 5 --json   stlhunt get
  printables:750641 --fields id,title,files   stlhunt bulk fetch freecad-
  library --dry-run

Options:
  -V, --version         Show version and exit.
  --format TEXT         Default output format: json|table|plaintext
  -o, --output PATH     Write command output to FILE instead of stdout
  -j, --json            Output JSON to stdout
  -p, --plaintext       Tab-separated stdout output for piping
  --no-color            Disable colored output
  -v, --verbose         Print progress information to stderr
  -q, --quiet           Suppress non-error stderr output
  --silent              Suppress non-error stderr output (synonym for --quiet)
  --debug               Print debug logging to stderr
  --fields TEXT         Comma-separated fields to include in JSON output
  --jq TEXT             jq expression to filter JSON output
  --install-completion  Install completion for the current shell.
  --show-completion     Show completion for the current shell, to copy it or
                        customize the installation.
  --help                Show this message and exit.

Commands:
  search      Search 3D printing platforms for models.
  get         Get full details for a specific 3D model.
  download    Download STL files and images for a 3D model.
  render      Render an STL file to isometric PNG image(s).
  gallery     Generate an image gallery wall from a directory of images.
  assess      Use Claude Vision to assess whether 3D models fit your needs.
  version     Print the stlhunt version and exit.
  docs        Print the embedded stlhunt README documentation to stdout.
  completion  Print a shell completion script for bash, zsh, or fish.
  sources     Manage and inspect 3D printing source platforms.
  config      Manage stlhunt configuration.
  skill       Manage the stlhunt Claude Code skill.
  auth        Manage authentication for 3D printing platforms.
  bulk        List and bulk-fetch open-license CAD / 3D model sources.

  Run stlhunt COMMAND --help for command-specific help.

  Report bugs to: https://github.com/roboalchemist/stlhunt/issues

  Home page: https://github.com/roboalchemist/stlhunt

```

## `assess`

```text

Usage: assess [OPTIONS] TARGET

  Use Claude Vision to assess whether 3D models fit your needs.

  Examples:     stlhunt assess ~/prints/ --prompt "wall mount for a 65-inch
  TV" --json     stlhunt assess mmf:12345 --prompt "planter for a windowsill"

Arguments:
  TARGET  Directory of images/STLs or model URL/ref  [required]

Options:
  --prompt TEXT         Describe what you need the model for  [default: Is
                        this a good 3D print for general use?]
  -m, --model TEXT      Claude model to use  [default: claude-
                        haiku-4-5-20251001]
  --max-images INTEGER  Max images to analyze  [default: 10]
  -f, --format TEXT     Output format: json|table|plaintext  [default: table]
  -j, --json            Output JSON to stdout
  -p, --plaintext       Tab-separated stdout output for piping
  --fields TEXT         Comma-separated fields to include in JSON output
  --jq TEXT             jq expression to filter JSON output
  --no-color            Disable colored output
  -v, --verbose         Print progress information to stderr
  -q, --quiet           Suppress non-error stderr output
  --silent              Suppress non-error stderr output (synonym for --quiet)
  --debug               Print debug logging to stderr
  -o, --output PATH     Write command output to FILE instead of stdout
  --help                Show this message and exit.

```

## `auth`

```text

Usage: auth [OPTIONS] COMMAND [ARGS]...

  Manage authentication for 3D printing platforms.

  Examples:   stlhunt auth status --json   stlhunt auth set printables
  <access-token> --dry-run   stlhunt auth import-state traceparts state.json
  --dry-run

Options:
  --help  Show this message and exit.

Commands:
  status          Show authentication status for all supported platforms.
  set             Set a session token or API key directly for a platform.
  import-state    Import auth from a Playwright/camoufox storage_state...
  import-cookies  Import session cookies from a browser or Netscape...

```

## `auth import-cookies`

```text

Usage: import-cookies [OPTIONS] SOURCE [COOKIE_FILE]

  Import session cookies from a browser or Netscape cookie file.

  Examples:     stlhunt auth import-cookies thingiverse
  ~/Downloads/cookies.txt     stlhunt auth import-cookies grabcad --from-
  browser firefox     stlhunt auth import-cookies thingiverse
  ~/Downloads/cookies.txt --dry-run

Arguments:
  SOURCE         Platform: thingiverse|grabcad|cgtrader  [required]
  [COOKIE_FILE]  Netscape cookie file path

Options:
  --from-browser TEXT  Browser to extract cookies from: chrome|firefox|safari
  --dry-run            Validate and show what would be imported without
                       writing
  -f, --format TEXT    Output format: json|table|plaintext  [default: table]
  -j, --json           Output JSON to stdout
  -p, --plaintext      Tab-separated stdout output for piping
  --fields TEXT        Comma-separated fields to include in JSON output
  --jq TEXT            jq expression to filter JSON output
  --no-color           Disable colored output
  -v, --verbose        Print progress information to stderr
  -q, --quiet          Suppress non-error stderr output
  --silent             Suppress non-error stderr output (synonym for --quiet)
  --debug              Print debug logging to stderr
  -o, --output PATH    Write command output to FILE instead of stdout
  --help               Show this message and exit.

```

## `auth import-state`

```text

Usage: import-state [OPTIONS] SOURCE STATE_FILE

  Import auth from a Playwright/camoufox storage_state JSON file.

  For printables: extracts the ``auth.access_token`` cookie and saves it as
  the printables bearer token (used as ``Authorization: Bearer`` on the
  GraphQL API).

  For makerworld: builds a Cookie header string from all *.makerworld.com
  cookies and saves it as the makerworld session cookie.

  For traceparts: validates the TraceParts cookies, replaces stale
  traceparts.com entries in the unified cookie store
  (``~/.config/stlhunt/cookies.json``), and saves a deduplicated Cookie header
  (apollo_auth, tp_hv, aws-waf-token, etc.) as traceparts_session_cookie.

  For grabcad: extracts the ``_grabcad_session`` cookie and saves it as
  grabcad_session_cookie.

  For thingiverse: extracts the website ``tv_access_token`` JWT from
  localStorage in the state origins plus Thingiverse cookies, saves the JWT as
  ``thingiverse_token``, and replaces thingiverse.com cookies in the unified
  cookie store. Use ``python tools/thingiverse_login.py`` to create this state
  headlessly from credentials/1Password.

  For mmf: imports MyMiniFactory website session cookies, saves them as
  ``mmf_session_cookie``, and replaces myminifactory.com cookies in the
  unified store so the website search/detail/download fallback works. Use
  ``python tools/myminifactory_login.py`` to create this state headlessly.

  Examples:     stlhunt auth import-state printables session.json     stlhunt
  auth import-state traceparts ~/.config/stlhunt/traceparts_state.json --json
  stlhunt auth import-state printables session.json --dry-run

Arguments:
  SOURCE      Platform:
              printables|makerworld|traceparts|grabcad|thingiverse|mmf
              [required]
  STATE_FILE  Playwright/camoufox storage_state JSON file (from
              browser.context.storage_state())  [required]

Options:
  --dry-run          Validate and show what would be imported without writing
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `auth set`

```text

Usage: set [OPTIONS] SOURCE VALUE

  Set a session token or API key directly for a platform.

  Examples:     stlhunt auth set printables <access-token>     stlhunt auth
  set printables <access-token> --dry-run

Arguments:
  SOURCE  Platform: thingiverse|grabcad|cgtrader|mmf|cults3d|printables|makerw
          orld|traceparts|webshare  [required]
  VALUE   Token/cookie/API key value to store  [required]

Options:
  --dry-run          Validate and show what would be saved without writing
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `auth status`

```text

Usage: status [OPTIONS]

  Show authentication status for all supported platforms.

  Examples:     stlhunt auth status --json

Options:
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `bulk`

```text

Usage: bulk [OPTIONS] COMMAND [ARGS]...

  List and bulk-fetch open-license CAD / 3D model sources.

  Examples:   stlhunt bulk list --json   stlhunt bulk info freecad-library
  stlhunt bulk fetch freecad-library --dest ~/Downloads/cad/ --dry-run

Options:
  --help  Show this message and exit.

Commands:
  list   List known bulk sources.
  fetch  Fetch files from one bulk source, or all sources.
  info   Show details for one bulk source.

```

## `bulk fetch`

```text

Usage: fetch [OPTIONS] NAME

  Fetch files from one bulk source, or all sources.

  Examples:     stlhunt bulk fetch freecad-library --dry-run --json
  stlhunt bulk fetch bolts --dest ~/Downloads/cad/

Arguments:
  NAME  Bulk source name, or "all"  [required]

Options:
  -d, --dest TEXT    Destination directory (default: ~/Downloads/stlhunt/bulk)
                     [default: ~/Downloads/stlhunt/bulk]
  --dry-run          Show what would be fetched without downloading
  -f, --force        Refetch already-downloaded files
  --include TEXT     Only fetch files matching this glob pattern (repeatable)
  --format TEXT      Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `bulk info`

```text

Usage: info [OPTIONS] NAME

  Show details for one bulk source.

  Examples:     stlhunt bulk info freecad-library --json

Arguments:
  NAME  Bulk source name  [required]

Options:
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `bulk list`

```text

Usage: list [OPTIONS]

  List known bulk sources.

  Examples:     stlhunt bulk list --json     stlhunt bulk list --category
  research --fields name,license

Options:
  -c, --category TEXT  Filter sources by category
  -f, --format TEXT    Output format: json|table|plaintext  [default: table]
  -j, --json           Output JSON to stdout
  -p, --plaintext      Tab-separated stdout output for piping
  --fields TEXT        Comma-separated fields to include in JSON output
  --jq TEXT            jq expression to filter JSON output
  --no-color           Disable colored output
  -v, --verbose        Print progress information to stderr
  -q, --quiet          Suppress non-error stderr output
  --silent             Suppress non-error stderr output (synonym for --quiet)
  --debug              Print debug logging to stderr
  -o, --output PATH    Write command output to FILE instead of stdout
  --help               Show this message and exit.

```

## `completion`

```text

Usage: completion [OPTIONS] [SHELL]

  Print a shell completion script for bash, zsh, or fish.

  Examples:     stlhunt completion bash > ~/.stlhunt-completion.bash

Arguments:
  [SHELL]  Shell: bash|zsh|fish  [default: bash]

Options:
  --help  Show this message and exit.

```

## `config`

```text

Usage: config [OPTIONS] COMMAND [ARGS]...

  Manage stlhunt configuration.

  Examples:   stlhunt config list --json   stlhunt config get default_format
  stlhunt config set default_format json --dry-run

Options:
  --help  Show this message and exit.

Commands:
  get   Get a configuration value.
  set   Set a configuration value and persist to config.json.
  list  List all configuration values (API keys masked).

```

## `config get`

```text

Usage: get [OPTIONS] KEY

  Get a configuration value.

  Examples:     stlhunt config get mmf_api_key --json

Arguments:
  KEY  Config key to retrieve  [required]

Options:
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `config list`

```text

Usage: list [OPTIONS]

  List all configuration values (API keys masked).

  Examples:     stlhunt config list --json

Options:
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `config set`

```text

Usage: set [OPTIONS] KEY VALUE

  Set a configuration value and persist to config.json.

  Examples:     stlhunt config set mmf_api_key YOUR_KEY --json     stlhunt
  config set default_format json --dry-run

Arguments:
  KEY    Config key  [required]
  VALUE  Value to set  [required]

Options:
  --dry-run          Show what would be saved without writing config.json
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `docs`

```text

Usage: docs [OPTIONS]

  Print the embedded stlhunt README documentation to stdout.

  Examples:     stlhunt docs | less

Options:
  --help  Show this message and exit.

```

## `download`

```text

Usage: download [OPTIONS] REF

  Download STL files and images for a 3D model.

  Examples:     stlhunt download mmf:12345 --dest ~/Downloads/prints/ --json
  stlhunt download printables:750641 --dry-run

Arguments:
  REF  Model reference: source:id or URL  [required]

Options:
  -d, --dest PATH    Destination directory  [default: .]
  --no-images        Skip image download
  --no-stl           Skip STL download
  --dry-run          Show planned file paths without downloading
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `gallery`

```text

Usage: gallery [OPTIONS] [DIRECTORY]

  Generate an image gallery wall from a directory of images.

  Examples:     stlhunt gallery ~/prints/ --cols 4 --json     stlhunt gallery
  ~/prints/ --render-stl --dry-run

Arguments:
  [DIRECTORY]  Directory containing images (and STL files)  [default: .]

Options:
  -o, --output PATH     Output HTML path (default: gallery.html in dir)
  -c, --cols INTEGER    Number of columns in the gallery grid  [default: 4]
  --wall / --no-wall    Also generate a mosaic image wall PNG  [default: wall]
  --render-stl          Auto-render any STL files found in directory
  --thumb-size INTEGER  Thumbnail size in pixels  [default: 256]
  --dry-run             Show output paths without writing gallery files
  -f, --format TEXT     Output format: json|table|plaintext  [default: table]
  -j, --json            Output JSON to stdout
  -p, --plaintext       Tab-separated stdout output for piping
  --fields TEXT         Comma-separated fields to include in JSON output
  --jq TEXT             jq expression to filter JSON output
  --no-color            Disable colored output
  -v, --verbose         Print progress information to stderr
  -q, --quiet           Suppress non-error stderr output
  --silent              Suppress non-error stderr output (synonym for --quiet)
  --debug               Print debug logging to stderr
  --help                Show this message and exit.

```

## `get`

```text

Usage: get [OPTIONS] REF

  Get full details for a specific 3D model.

  Examples:     stlhunt get mmf:12345 --json     stlhunt get
  "https://www.thingiverse.com/thing:12345" --fields id,title,files

Arguments:
  REF  Model reference: source:id or URL  [required]

Options:
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `render`

```text

Usage: render [OPTIONS] STL_FILE

  Render an STL file to isometric PNG image(s).

  Examples:     stlhunt render part.stl --angles 3 --size 1024 --json
  stlhunt render part.stl --dry-run

Arguments:
  STL_FILE  Path to STL file  [required]

Options:
  -o, --output PATH     Output PNG path (default: <stl_name>.png)
  --size INTEGER        Image size in pixels (NxN)  [default: 512]
  -a, --angles INTEGER  Number of render angles (1=isometric,
                        3=isometric+xy+xz, N=evenly spaced)  [default: 1]
  --bg TEXT             Background color hex  [default: #2b2b2b]
  --dry-run             Show output PNG path(s) without rendering
  -f, --format TEXT     Output format: json|table|plaintext  [default: table]
  -j, --json            Output JSON to stdout
  -p, --plaintext       Tab-separated stdout output for piping
  --fields TEXT         Comma-separated fields to include in JSON output
  --jq TEXT             jq expression to filter JSON output
  --no-color            Disable colored output
  -v, --verbose         Print progress information to stderr
  -q, --quiet           Suppress non-error stderr output
  --silent              Suppress non-error stderr output (synonym for --quiet)
  --debug               Print debug logging to stderr
  --help                Show this message and exit.

```

## `search`

```text

Usage: search [OPTIONS] QUERY

  Search 3D printing platforms for models.

  Examples:     stlhunt search "wall mount" --limit 5 --json     stlhunt
  search "bearing" --source freecad --format json --fields id,title,url
  stlhunt search "benchy" --source cults3d --free --no-collage

Arguments:
  QUERY  Search query  [required]

Options:
  -s, --source TEXT       Platform: all|open|thingiverse|printables|mmf|cults3
                          d|thangs|pinshape|fab|makerworld|makeronline|cgtrade
                          r|nih3d|grabcad|nasa3d|smithsonian|freecad|sparkfun|
                          prusa|mujoco|voron|kicad|gazebo|traceparts|turbosqui
                          d|crealitycloud|youmagine|threeding|3dwarehouse|tink
                          ercad|cncking  [default: all]
  -n, --limit INTEGER     Max results per source (default: source website max
                          page size)
  -f, --format TEXT       Output format: json|table|plaintext  [default:
                          table]
  -j, --json              Output JSON to stdout
  -p, --plaintext         Tab-separated stdout output for piping
  --fields TEXT           Comma-separated fields to include in JSON output
  --jq TEXT               jq expression to filter JSON output
  --no-color              Disable colored output
  -v, --verbose           Print progress information to stderr
  -q, --quiet             Suppress non-error stderr output
  --silent                Suppress non-error stderr output (synonym for
                          --quiet)
  --debug                 Print debug logging to stderr
  --collage PATH          Write the collage PNG to PATH instead of the auto-
                          generated temp search-page folder (plus
                          PATH_manifest.json).
  --no-collage            Skip the auto-generated collage and thumbnail
                          downloads.
  --collage-cols INTEGER  Columns in the collage grid  [default: 4]
  --collage-size INTEGER  Thumbnail size in px  [default: 256]
  --free                  Only return results known to be free (price 0). Paid
                          and unknown-priced results are excluded; requires
                          price-aware sources such as cults3d.
  -o, --output PATH       Write command output to FILE instead of stdout
  --help                  Show this message and exit.

```

## `skill`

```text

Usage: skill [OPTIONS] COMMAND [ARGS]...

  Manage the stlhunt Claude Code skill.

  Examples:   stlhunt skill print   stlhunt skill add --dest
  /tmp/skills/stlhunt --dry-run

Options:
  --help  Show this message and exit.

Commands:
  print  Print the stlhunt Claude Code skill (SKILL.md) to stdout.
  add    Install the stlhunt skill into your Claude Code skills directory.

```

## `skill add`

```text

Usage: add [OPTIONS]

  Install the stlhunt skill into your Claude Code skills directory.

  Examples:     stlhunt skill add     stlhunt skill add --dest
  /tmp/skills/stlhunt     stlhunt skill add --dest /tmp/skills/stlhunt --dry-
  run

Options:
  -d, --dest TEXT  Destination directory (default: ~/.claude/skills/stlhunt/)
  --dry-run        Show the install target without writing skill files
  --help           Show this message and exit.

```

## `skill print`

```text

Usage: print [OPTIONS]

  Print the stlhunt Claude Code skill (SKILL.md) to stdout.

  Examples:     stlhunt skill print > /tmp/stlhunt-skill.md

Options:
  --help  Show this message and exit.

```

## `sources`

```text

Usage: sources [OPTIONS] COMMAND [ARGS]...

  Manage and inspect 3D printing source platforms.

  Examples:   stlhunt sources list --json   stlhunt sources info printables
  stlhunt sources proxy-test --source printables

Options:
  --help  Show this message and exit.

Commands:
  list        List all configured 3D printing sources and their status.
  info        Show detailed info about a specific source.
  proxy-test  Test proxy connectivity by making a request through the...

```

## `sources info`

```text

Usage: info [OPTIONS] SOURCE

  Show detailed info about a specific source.

  Examples:     stlhunt sources info printables --json

Arguments:
  SOURCE  Source name: thingiverse|printables|mmf|cults3d|thangs|pinshape|fab|
          makerworld|makeronline|cgtrader|nih3d|grabcad|nasa3d|smithsonian|fre
          ecad|sparkfun|prusa|mujoco|voron|kicad|gazebo|traceparts|turbosquid|
          crealitycloud|youmagine|threeding|3dwarehouse|tinkercad|cncking
          [required]

Options:
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `sources list`

```text

Usage: list [OPTIONS]

  List all configured 3D printing sources and their status.

  Examples:     stlhunt sources list --json     stlhunt sources list --no-
  color

Options:
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -a, --all          Show all registered sources (default)  [default: True]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `sources proxy-test`

```text

Usage: proxy-test [OPTIONS]

  Test proxy connectivity by making a request through the configured proxy.

  Examples:     stlhunt sources proxy-test --source printables --json

Options:
  -s, --source TEXT  Test proxy as used for this source (honours
                     use_proxy_for)
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

## `version`

```text

Usage: version [OPTIONS]

  Print the stlhunt version and exit.

  Examples:     stlhunt version --json

Options:
  -f, --format TEXT  Output format: json|table|plaintext  [default: table]
  -j, --json         Output JSON to stdout
  -p, --plaintext    Tab-separated stdout output for piping
  --fields TEXT      Comma-separated fields to include in JSON output
  --jq TEXT          jq expression to filter JSON output
  --no-color         Disable colored output
  -v, --verbose      Print progress information to stderr
  -q, --quiet        Suppress non-error stderr output
  --silent           Suppress non-error stderr output (synonym for --quiet)
  --debug            Print debug logging to stderr
  -o, --output PATH  Write command output to FILE instead of stdout
  --help             Show this message and exit.

```

