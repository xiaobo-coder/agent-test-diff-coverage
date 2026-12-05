"""pytest plugin (runs INSIDE the container only). Two jobs:
1. Time caps: MA_TEST_CAP (s per test, SIGALRM) and MA_SESSION_CAP (s, stop the session cleanly so coverage is saved).
2. Mode (b) 'unmocked': when MA_DISABLE points to a JSON list of {module, qualname}, any unittest.mock patch or
   monkeypatch.setattr whose ORIGINAL object is one of those objects (identity) becomes a passthrough to the real code:
   - module/instance attribute: the mock the test receives stays installed, but its side_effect is pinned to the
     original callable (test writes to side_effect/return_value are ignored), so the real code runs and call
     recording still works;
   - class attribute holding a function: a real function wrapper is installed that records the call on the test's mock
     (without self, as a mock on a class would) and then calls the original;
   - explicit replacement objects (patch(x, new) / monkeypatch.setattr): the original is put back / the setattr is skipped.
   Interceptions are appended to MA_HITS (one JSON line each)."""
import importlib, inspect, json, os, signal, time, types
from unittest import mock

_T0 = time.time()
_TARGETS = None


def _hit(**kw):
    p = os.environ.get('MA_HITS')
    if p:
        with open(p, 'a') as fh:
            fh.write(json.dumps(kw) + '\n')


def _targets():
    global _TARGETS
    if _TARGETS is None:
        _TARGETS = []
        p = os.environ.get('MA_DISABLE')
        specs = json.load(open(p)) if p and os.path.exists(p) else []
        for s in specs:
            try:
                obj = importlib.import_module(s['module'])
                for part in s['qualname'].split('.'):
                    obj = inspect.getattr_static(obj, part) if isinstance(obj, type) else getattr(obj, part)
                if isinstance(obj, (staticmethod, classmethod)):
                    obj = obj.__func__
                _TARGETS.append((s, obj))
                _hit(event='resolved', spec=s, file=getattr(inspect.getmodule(obj), '__file__', None))
            except Exception as e:  # noqa: BLE001
                _hit(event='resolve_failed', spec=s, error=repr(e)[:200])
    return _TARGETS


def _is_target(orig):
    if orig is None:
        return None
    cands = {id(orig)}
    for a in ('__func__', '__wrapped__'):
        x = getattr(orig, a, None)
        if x is not None:
            cands.add(id(x))
    for s, obj in _targets():
        if id(obj) in cands:
            return s
    return None


def _pin(m, real):
    """Make mock m call `real` regardless of later side_effect/return_value writes by the test."""
    inner = getattr(m, 'mock', None) if isinstance(m, types.FunctionType) else m
    if not isinstance(inner, mock.NonCallableMock):
        return False
    cls = type(inner)
    cls.side_effect = property(lambda self: real, lambda self, v: None)
    return True


def _install():
    if not os.environ.get('MA_DISABLE'):
        return
    orig_enter, orig_exit = mock._patch.__enter__, mock._patch.__exit__

    def enter(self):
        try:
            target = self.getter()
            static = inspect.getattr_static(target, self.attribute) if isinstance(target, type) else None
            orig = getattr(target, self.attribute)
        except Exception:  # noqa: BLE001
            return orig_enter(self)
        spec = _is_target(static if static is not None else orig) or _is_target(orig)
        if not spec:
            return orig_enter(self)
        explicit = self.new is not mock.DEFAULT
        res = orig_enter(self)
        installed = getattr(target, self.attribute)
        if explicit:
            setattr(target, self.attribute, static if static is not None else orig)
            _hit(event='patch_explicit_restored', spec=spec)
        elif isinstance(target, type) and isinstance(static, types.FunctionType):
            rec = installed
            _pin(rec, lambda *a, **k: mock.DEFAULT)

            def wrapper(self_, *a, **k):
                try:
                    rec(*a, **k)
                except Exception:  # noqa: BLE001
                    pass
                return static(self_, *a, **k)
            setattr(target, self.attribute, wrapper)
            _hit(event='patch_class_attr_wrapped', spec=spec)
        elif isinstance(target, type) and static is not None and not callable(installed):
            setattr(target, self.attribute, static); _hit(event='patch_restored_static', spec=spec)
        else:
            ok = _pin(installed, orig)
            if not ok:
                setattr(target, self.attribute, orig)
            _hit(event='patch_pinned' if ok else 'patch_restored', spec=spec)
        return res
    mock._patch.__enter__ = enter

    try:
        from _pytest.monkeypatch import MonkeyPatch, derive_importpath, notset
    except Exception:  # noqa: BLE001
        return
    orig_set = MonkeyPatch.setattr

    def setattr_(self, target, name=notset, value=notset, raising=True):
        try:
            if isinstance(target, str) and value is notset:
                aname, obj = derive_importpath(target, raising)
                orig = getattr(obj, aname, None)
                if isinstance(obj, type):
                    orig = inspect.getattr_static(obj, aname, orig)
            else:
                orig = inspect.getattr_static(target, name, None) if isinstance(target, type) else getattr(target, name, None)
            spec = _is_target(orig)
            if spec:
                _hit(event='monkeypatch_skipped', spec=spec)
                return None
        except Exception:  # noqa: BLE001
            pass
        return orig_set(self, target, name, value, raising)
    MonkeyPatch.setattr = setattr_


class _Cap(Exception):
    pass


def _alarm(signum, frame):
    raise _Cap('ma test time cap')


def pytest_configure(config):
    _install()


def pytest_runtest_protocol(item, nextitem):
    cap = float(os.environ.get('MA_SESSION_CAP', '0') or 0)
    if cap and time.time() - _T0 > cap:
        item.session.shouldstop = 'ma session cap'
        p = os.environ.get('MA_CAPFLAG')
        if p:
            open(p, 'w').write('capped')
    return None


def pytest_runtest_call(item):
    t = int(float(os.environ.get('MA_TEST_CAP', '0') or 0))
    if t:
        signal.signal(signal.SIGALRM, _alarm); signal.alarm(t)


def pytest_runtest_teardown(item):
    if os.environ.get('MA_TEST_CAP'):
        signal.alarm(0)
