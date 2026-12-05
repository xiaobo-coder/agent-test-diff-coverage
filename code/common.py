"""Shared definitions (frozen in PLAN.md section 3). Host side only; no repo code is executed here."""
import re

AGENTS = ['Claude_Code', 'Cursor', 'Devin', 'OpenAI_Codex']
SEED = 20261204
# runnable pytest-style test file (pytest default discovery names)
TEST_FILE = re.compile(r'(^|/)test_[^/]*\.py$|(^|/)[^/]*_test\.py$')
# any test-ish path (excluded from "source")
TESTISH = re.compile(r'(^|/)(tests?|testing|test_utils?)/|(^|/)test_[^/]*\.py$|_tests?\.py$|(^|/)conftest\.py$')
NONSRC_DIR = re.compile(r'(^|/)(docs?|examples?|samples?|scripts?|benchmarks?|migrations|\.github|cookbook|notebooks?)/')
NONSRC_FILE = re.compile(r'(^|/)(setup|noxfile|manage|conftest|fabfile|tasks)\.py$')


def is_test(path):
    return bool(TEST_FILE.search(path))


def is_src(path):
    return path.endswith('.py') and not TESTISH.search(path) and not NONSRC_DIR.search(path) and not NONSRC_FILE.search(path)


BOT_AUTHOR = re.compile(r'(?i)bot\b|\[bot\]|dependabot|renovate|github-actions|copilot|devin|codex|chatgpt|openai|cursor|claude|'
                        r'anthropic|jules|sweep|coderabbit|pre-commit|autofix|mergify|allcontributors|snyk|codegen|openhands|aider')
AGENT_TRAILER = re.compile(r'(?i)co-authored-by:\s*(claude|copilot|devin|cursor|codex|chatgpt|openai|jules|openhands|aider)|'
                           r'generated with \[?claude|devin run|cursor agent|codex task|chatgpt\.com/codex|app\.devin\.ai|\U0001F916')
