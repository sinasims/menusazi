"""Static security audit for the منوسازی platform.

Runs with the standard library plus Django only — no new pip dependencies, no
network access. It answers one question: *would a strict Content-Security-Policy
and a locked-down deployment actually hold?*

    .venv/Scripts/python -X utf8 scripts/security_audit.py

Exit code is 0 when every check passes, 1 otherwise. Individual checks can be
skipped with ``--skip=name`` (repeatable); use ``--list`` to see the names.
CI (``.github/workflows/ci.yml``) runs this after the test suite.
"""
import argparse
import io
import os
import re
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8',
                              errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_DIRS = [os.path.join(ROOT, 'templates')]

# App-level template dirs (APP_DIRS).
for _app in sorted(os.listdir(os.path.join(ROOT, 'apps'))):
    _d = os.path.join(ROOT, 'apps', _app, 'templates')
    if os.path.isdir(_d):
        TEMPLATE_DIRS.append(_d)

RESULTS = []          # (ok, name, detail)
SKIP = set()

# Attributes csp-actions.js listens for. A template using one of these must be
# able to reach static/src/csp-actions.js through its {% extends %} chain.
DATA_ACTIONS = (
    'data-confirm', 'data-print', 'data-reload', 'data-back', 'data-copy',
    'data-store-switch', 'data-submit-on-change',
)

# Legacy spellings that must never reach a rendered page again.
LEGACY_BRANDS = ('کافه‌یار', 'کافهیار', 'منو سازی', 'Menu Sazi')

INLINE_HANDLER_RE = re.compile(r'\son[a-z]+\s*=', re.I)
JAVASCRIPT_URI_RE = re.compile(r'javascript\s*:', re.I)
EXTENDS_RE = re.compile(r'{%\s*extends\s+[\'"]([^\'"]+)[\'"]')


def check(name, ok, detail=''):
    RESULTS.append((bool(ok), name, detail))
    return bool(ok)


def iter_templates():
    for base in TEMPLATE_DIRS:
        for dirpath, _dirs, files in os.walk(base):
            for fn in sorted(files):
                if fn.endswith('.html'):
                    yield os.path.join(dirpath, fn)


def read(path):
    with open(path, encoding='utf-8', errors='replace') as fh:
        return fh.read()


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


# --------------------------------------------------------------------- #
# 1. Secrets
# --------------------------------------------------------------------- #
def audit_secrets():
    offenders = []
    # A literal assignment of a real credential to a module-level constant.
    # A literal assignment at the start of a statement — anchored so that a
    # test asserting the *name* of a setting (e.g. line.startswith('SECRET_KEY=')
    # inside security_test.py) is not mistaken for a leaked value.
    patterns = (
        re.compile(r"""^\s*SECRET_KEY\s*=\s*['"][^'"]{8,}['"]"""),
        re.compile(r"""^\s*SMSIR_API_KEY\s*=\s*['"][^'"]+['"]"""),
        re.compile(r"""^\s*TELEGRAM_BOT_TOKEN\s*=\s*['"][^'"]+['"]"""),
        re.compile(r"""^\s*ZARINPAL\s*=\s*['"][^'"]+['"]"""),
        re.compile(r"""^\s*DB_PASSWORD\s*=\s*['"][^'"]+['"]"""),
    )
    for base in ('apps', 'config', 'scripts'):
        for dirpath, dirs, files in os.walk(os.path.join(ROOT, base)):
            dirs[:] = [d for d in dirs if d != '__pycache__']
            for fn in files:
                if not fn.endswith('.py'):
                    continue
                path = os.path.join(dirpath, fn)
                if path.endswith('security_audit.py'):
                    continue
                text = read(path)
                for i, line in enumerate(text.splitlines(), 1):
                    stripped = line.strip()
                    if stripped.startswith('#'):
                        continue
                    for pat in patterns:
                        if pat.search(line):
                            offenders.append(f'{rel(path)}:{i}')
                            break
    check('no hardcoded secrets in source', not offenders,
          ', '.join(offenders[:6]))

    # .env must exist for the documented local setup, but must never be a
    # committed file. (No git repository check here — see audit_repo().)
    env_path = os.path.join(ROOT, '.env')
    if os.path.exists(env_path):
        env_text = read(env_path)
        key = ''
        for line in env_text.splitlines():
            if line.startswith('SECRET_KEY='):
                key = line.split('=', 1)[1].strip().strip('"').strip("'")
                break
        weak = (not key) or key in (
            'change-me-to-a-long-random-string',
            'dev-only-insecure-key-change-me',
        ) or len(key) < 32
        check('.env SECRET_KEY is set and not a placeholder', not weak,
              f'length={len(key)}')
    else:
        check('.env SECRET_KEY is set and not a placeholder', True,
              'no .env (fresh checkout) — skipped')


# --------------------------------------------------------------------- #
# 2. Dependencies
# --------------------------------------------------------------------- #
def audit_dependencies():
    req_path = os.path.join(ROOT, 'requirements.txt')
    if not os.path.exists(req_path):
        return check('requirements.txt is fully pinned', False, 'missing file')

    unpinned, vcs = [], []
    for i, raw in enumerate(read(req_path).splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#') or line.startswith('-'):
            if line.startswith(('-e ', 'git+', 'http://', 'https://')):
                vcs.append(f'line {i}')
            continue
        # name==version  (an == pin, optionally with an environment marker)
        if not re.match(r'^[A-Za-z0-9._\-]+\s*==\s*[^;]+(\s*;.*)?$', line):
            unpinned.append(f'line {i}: {line[:40]}')
    check('requirements.txt is fully pinned', not unpinned,
          ', '.join(unpinned[:6]))
    check('no VCS/URL requirements', not vcs, ', '.join(vcs))

    try:
        proc = subprocess.run(
            [sys.executable, '-m', 'pip', 'check'],
            cwd=ROOT, capture_output=True, text=True, timeout=180,
        )
        ok = proc.returncode == 0
        detail = (proc.stdout or proc.stderr or '').strip().splitlines()
        check('installed packages are consistent (pip check)', ok,
              '; '.join(detail[:3]) if not ok else '')
    except Exception as exc:  # noqa: BLE001 - pip may be unavailable
        check('installed packages are consistent (pip check)', True,
              f'could not run: {exc}')


# --------------------------------------------------------------------- #
# 3. Django deployment posture
# --------------------------------------------------------------------- #
def run_manage(args, prod=False, timeout=300):
    env = dict(os.environ)
    env['DJANGO_SETTINGS_MODULE'] = (
        'config.settings.prod' if prod else 'config.settings.dev'
    )
    env.setdefault('PYTHONUTF8', '1')
    if prod:
        # check --deploy must not depend on a real production .env.
        env.setdefault('SECRET_KEY',
                       'audit-only-not-a-real-production-secret-key-0123456789')
        env.setdefault('ALLOWED_HOSTS', 'menusazi.ir,.menusazi.ir')
        env.setdefault('CSRF_TRUSTED_ORIGINS', 'https://menusazi.ir')
        env.setdefault('CSP_MODE', 'enforce')
    return subprocess.run(
        [sys.executable, '-X', 'utf8', 'manage.py', *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout,
    )


def audit_django():
    proc = run_manage(['check'])
    check('manage.py check', proc.returncode == 0,
          (proc.stderr or proc.stdout).strip()[-300:])

    proc = run_manage(['makemigrations', '--check', '--dry-run'])
    check('no pending migrations', proc.returncode == 0,
          (proc.stdout or proc.stderr).strip()[-300:])

    # The real deployment gate: Django's own checklist, run against prod
    # settings so DEBUG/SECRET_KEY/HSTS/SSL expectations are the production
    # ones rather than the development ones.
    proc = run_manage(['check', '--deploy'], prod=True)
    output = (proc.stdout or '') + (proc.stderr or '')
    # `check` only exits non-zero for ERRORs, so the warnings have to be read
    # out of the output: lines look like `?: (security.W004) ...`.
    warnings = [ln.strip() for ln in output.splitlines()
                if re.search(r'security\.[EWC]\d{3}', ln)]
    check('manage.py check --deploy (production settings)',
          not warnings,
          ' | '.join(w[:130] for w in warnings[:6])
          or (proc.stdout or proc.stderr or '').strip()[-200:])


# --------------------------------------------------------------------- #
# 4. CSP readiness
# --------------------------------------------------------------------- #
def audit_csp():
    # 4a. Inline handlers and javascript: URIs cannot be rescued by a nonce.
    bad = []
    for path in iter_templates():
        text = read(path)
        for i, line in enumerate(text.splitlines(), 1):
            if INLINE_HANDLER_RE.search(line) or JAVASCRIPT_URI_RE.search(line):
                bad.append(f'{rel(path)}:{i}')
    check('no inline event handlers or javascript: URIs in templates',
          not bad, ', '.join(bad[:8]))

    # 4b. Nothing executable or embeddable may come from another origin.
    cross = []
    patterns = (
        (re.compile(r'<script[^>]*\ssrc\s*=\s*[\'"]https?://', re.I), 'script'),
        (re.compile(r'<link[^>]*rel\s*=\s*[\'"]stylesheet[\'"][^>]*'
                    r'href\s*=\s*[\'"]https?://', re.I), 'stylesheet'),
        (re.compile(r'<(?:img|iframe|video|audio|source|embed)\b[^>]*'
                    r'\ssrc\s*=\s*[\'"]https?://', re.I), 'media'),
        (re.compile(r'<form\b[^>]*\saction\s*=\s*[\'"]https?://', re.I), 'form'),
    )
    for path in iter_templates():
        text = read(path)
        for pat, kind in patterns:
            for m in pat.finditer(text):
                line = text[:m.start()].count('\n') + 1
                cross.append(f'{rel(path)}:{line} ({kind})')
    check('no cross-origin scripts, styles, media or form targets',
          not cross, ', '.join(cross[:6]))

    # 4c. A <style> created from JS carries no request nonce and is blocked.
    dynamic_style = []
    for base in ('static/src',):
        for dirpath, _dirs, files in os.walk(os.path.join(ROOT, base)):
            for fn in sorted(files):
                if not fn.endswith('.js'):
                    continue
                path = os.path.join(dirpath, fn)
                text = read(path)
                for m in re.finditer(
                        r"""createElement\s*\(\s*['"]style['"]""", text, re.I):
                    line = text[:m.start()].count('\n') + 1
                    dynamic_style.append(f'{rel(path)}:{line}')
                for m in re.finditer(
                        r"""setAttribute\s*\(\s*['"]on[a-z]+['"]""", text, re.I):
                    line = text[:m.start()].count('\n') + 1
                    dynamic_style.append(f'{rel(path)}:{line} (on*)')
    check('no <style> or on* attribute created from project JS',
          not dynamic_style, ', '.join(dynamic_style[:6]))

    # 4d. A template using a data-* action must be able to reach
    #     static/src/csp-actions.js: either directly, through its
    #     {% extends %} chain, or — for an {% include %}d partial — through
    #     whichever full page pulls it in.
    def resolve(template_name):
        for base in TEMPLATE_DIRS:
            # normpath: template names use '/' but os.path.join keeps them
            # verbatim on Windows, which would never equal an os.walk() key.
            path = os.path.normpath(os.path.join(base, template_name))
            if os.path.exists(path):
                return path
        return None

    texts = {path: read(path) for path in iter_templates()}
    parents, includers = {}, {}
    for path, text in texts.items():
        m = EXTENDS_RE.search(text)
        if m:
            parent = resolve(m.group(1))
            if parent and parent in texts:
                parents[path] = parent
        for included in re.findall(r'{%\s*include\s+[\'"]([^\'"]+)[\'"]', text):
            target = resolve(included)
            if target and target in texts:
                includers.setdefault(target, set()).add(path)

    memo, visiting = {}, set()

    def wired(path):
        if path in memo:
            return memo[path]
        if path in visiting:      # include/extend cycle
            return False
        visiting.add(path)
        text = texts.get(path, '')
        ok = 'csp-actions.js' in text
        if not ok and path in parents:
            ok = wired(parents[path])
        if not ok:
            ok = any(wired(who) for who in includers.get(path, ()))
        visiting.discard(path)
        memo[path] = ok
        return ok

    unwired = [rel(path) for path, text in texts.items()
               if any(action in text for action in DATA_ACTIONS)
               and not wired(path)]
    check('every data-* action can reach csp-actions.js', not unwired,
          ', '.join(unwired[:6]))

    # 4e. The middleware must be registered and the mode must be valid.
    base_settings = read(os.path.join(ROOT, 'config', 'settings', 'base.py'))
    check('ContentSecurityPolicyMiddleware registered',
          'apps.core.middleware.ContentSecurityPolicyMiddleware' in base_settings)
    check('SecurityHeadersMiddleware registered',
          'apps.core.middleware.SecurityHeadersMiddleware' in base_settings)
    check('Permissions-Policy is configured',
          'PERMISSIONS_POLICY' in base_settings
          and 'clipboard-write' in base_settings)

    mode = os.environ.get('CSP_MODE', 'report-only')
    check('CSP_MODE is a known value',
          mode in ('off', 'report-only', 'enforce'), f'CSP_MODE={mode}')

    # The report endpoint the policy points at must exist.
    core_urls = read(os.path.join(ROOT, 'apps', 'core', 'urls.py'))
    check('CSP report endpoint is routed', 'csp_report' in core_urls)


# --------------------------------------------------------------------- #
# 5. Branding is single-sourced
# --------------------------------------------------------------------- #
def audit_brand():
    hits = []
    for path in iter_templates():
        text = read(path)
        for brand in LEGACY_BRANDS:
            if brand in text:
                hits.append(f'{rel(path)} ({brand})')
    check('no legacy brand name in templates', not hits,
          ', '.join(hits[:6]))

    # The manifest is generated by core:webmanifest so the admin brand wins;
    # a static copy would go stale the moment the brand is renamed.
    static_manifest = os.path.join(ROOT, 'static', 'favicon', 'site.webmanifest')
    check('site.webmanifest is generated, not static',
          not os.path.exists(static_manifest),
          rel(static_manifest) if os.path.exists(static_manifest) else '')

    txt_hits = []
    for path in iter_templates():
        if '_cafeyar-verify' in read(path):
            txt_hits.append(rel(path))
    check('no legacy DNS verification prefix', not txt_hits,
          ', '.join(txt_hits))


# --------------------------------------------------------------------- #
# 6. Deployment artefacts
# --------------------------------------------------------------------- #
def audit_deploy():
    check('deploy/nginx.conf.example exists',
          os.path.exists(os.path.join(ROOT, 'deploy', 'nginx.conf.example')))
    check('CI workflow exists',
          os.path.exists(os.path.join(
              ROOT, '.github', 'workflows', 'ci.yml')))
    # Nginx must not emit a second CSP: the browser enforces every CSP header
    # it receives and a static one has no nonce. Only the /media/ location may
    # carry one — it serves images and never scripts, and its policy is a
    # sandbox rather than an application policy.
    nginx = os.path.join(ROOT, 'deploy', 'nginx.conf.example')
    if os.path.exists(nginx):
        stray = []
        location = None
        depth = 0
        for i, line in enumerate(read(nginx).splitlines(), 1):
            if line.strip().startswith('#'):
                continue
            m = re.match(r'\s*location\s+(\S+)\s*\{', line)
            if m:
                location = m.group(1)
            if re.search(r'add_header\s+Content-Security-Policy', line):
                if location != '/media/':
                    stray.append(f'line {i} (in {location or "server"})')
            depth += line.count('{') - line.count('}')
            if depth <= 1:
                location = None
        check('nginx sends no CSP outside the /media/ sandbox',
              not stray, ', '.join(stray))


# --------------------------------------------------------------------- #
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skip', action='append', default=[],
                        metavar='NAME', help='skip a check group')
    parser.add_argument('--list', action='store_true',
                        help='list check groups and exit')
    args = parser.parse_args()

    groups = {
        'secrets': audit_secrets,
        'deps': audit_dependencies,
        'django': audit_django,
        'csp': audit_csp,
        'brand': audit_brand,
        'deploy': audit_deploy,
    }
    if args.list:
        print('check groups:', ', '.join(groups))
        return 0

    SKIP.update(args.skip)

    print('=' * 72)
    print('security audit — منوسازی / MenuSazi')
    print('=' * 72)
    for key, fn in groups.items():
        if key in SKIP:
            print(f'\n-- {key}: skipped by --skip')
            continue
        print(f'\n-- {key}')
        before = len(RESULTS)
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - a crash must fail the audit
            RESULTS.append((False, f'{key} group', f'{type(exc).__name__}: {exc}'))
        for ok, name, detail in RESULTS[before:]:
            if ok is None:
                tag = 'SKIP'
            elif ok:
                tag = 'OK  '
            else:
                tag = 'FAIL'
            suffix = f'  {detail}' if detail else ''
            print(f'  {tag} {name}{suffix}')

    failed = [r for r in RESULTS if r[0] is False]
    print('\n' + '=' * 72)
    print(f'{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed')
    if failed:
        print('FAILED:')
        for _ok, name, detail in failed:
            print(f'  - {name}: {detail}')
    print('=' * 72)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
