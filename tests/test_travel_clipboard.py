import ctypes
from types import SimpleNamespace

import pytest

import travel_clipboard


@pytest.mark.parametrize(
    ("copied", "expected"),
    [
        ("/travel 21,66", "/travel 21,66"),
        ("  /TRAVEL\t-3, +008\t", "/travel -3,8"),
        ("/travel 0 , -19", "/travel 0,-19"),
        ("/travel -0,0", "/travel 0,0"),
    ],
)
def test_normalizes_one_copied_travel_command(copied, expected):
    assert travel_clipboard.parse_travel_command(copied) == expected


@pytest.mark.parametrize(
    "copied",
    [
        "some text /travel 21,66",
        "/invite 21,66",
        "/travel 21,",
        "/travel 21,6.6",
        "/travel 21,66\n",
        "/travel 21,66\r\n/invite Somebody",
        "/travel 21,66\u2028",
        "/travel 21,66; other",
        "/travel 21,66\x00extra",
        "/travel ２１,６６",
        "/travel " + "1" * 1000 + ",66",
    ],
)
def test_ignores_other_clipboard_contents(copied):
    assert travel_clipboard.parse_travel_command(copied) is None


class FakeClipboard:
    def __init__(self):
        self.sequence = 20
        self.busy = False
        self.reads = 0
        self.closes = 0
        self.text = "/travel 21,66"

    def GetClipboardSequenceNumber(self):
        return self.sequence

    def OpenClipboard(self, _owner):
        return not self.busy

    def CloseClipboard(self):
        self.closes += 1

    def read(self):
        self.reads += 1
        return travel_clipboard.parse_travel_command(self.text)


@pytest.fixture
def clipboard(monkeypatch):
    clipboard = FakeClipboard()
    mutexes = {}

    def create_mutex(_security, _initial_owner, _name):
        handle = len(mutexes) + 1
        mutexes[handle] = False
        return handle

    def wait(handle, _timeout):
        if any(mutexes.values()):
            return 0x102  # WAIT_TIMEOUT
        mutexes[handle] = True
        return travel_clipboard.WAIT_OBJECT_0

    monkeypatch.setattr(travel_clipboard, "user32", clipboard)
    monkeypatch.setattr(travel_clipboard, "kernel32", SimpleNamespace(
        CreateMutexW=create_mutex,
        WaitForSingleObject=wait,
        ReleaseMutex=lambda handle: mutexes.update({handle: False}),
        CloseHandle=mutexes.pop,
    ))
    monkeypatch.setattr(travel_clipboard, "_read_travel_command", clipboard.read)
    return clipboard


def test_skips_existing_text_and_consumes_each_copy_once(clipboard):
    listener = travel_clipboard.TravelClipboard()
    assert listener.poll() is None
    assert clipboard.reads == 0
    clipboard.sequence += 1
    assert listener.poll() == "/travel 21,66"
    assert listener.poll() is None
    clipboard.sequence += 1  # Copying the same text again is a new request.
    assert listener.poll() == "/travel 21,66"
    assert clipboard.reads == clipboard.closes == 2


def test_retries_after_copying_app_releases_the_clipboard(clipboard):
    listener = travel_clipboard.TravelClipboard()
    clipboard.sequence += 1
    clipboard.busy = True
    assert listener.poll() is None
    assert clipboard.reads == clipboard.closes == 0
    clipboard.busy = False
    assert listener.poll() == "/travel 21,66"
    assert clipboard.closes == 1


def test_locked_clipboard_expires_and_new_copy_still_works(clipboard, monkeypatch):
    elapsed = 0.0
    monkeypatch.setattr(travel_clipboard, "monotonic", lambda: elapsed)
    listener = travel_clipboard.TravelClipboard()
    clipboard.sequence += 1
    clipboard.busy = True
    assert listener.poll() is None
    elapsed = travel_clipboard.CLIPBOARD_RETRY_SECONDS + 0.1
    clipboard.busy = False
    assert listener.poll() is None
    assert clipboard.reads == 0
    clipboard.sequence += 1
    assert listener.poll() == "/travel 21,66"


@pytest.mark.parametrize("error", [OSError, ValueError])
def test_malformed_native_clipboard_read_is_consumed(clipboard, monkeypatch, error):
    listener = travel_clipboard.TravelClipboard()
    clipboard.sequence += 1

    def malformed():
        raise error("Invalid clipboard data")

    monkeypatch.setattr(travel_clipboard, "_read_travel_command", malformed)
    assert listener.poll() is None
    assert clipboard.closes == 1
    monkeypatch.setattr(travel_clipboard, "_read_travel_command", clipboard.read)
    assert listener.poll() is None
    assert clipboard.reads == 0
    clipboard.sequence += 1
    assert listener.poll() == "/travel 21,66"


def test_ignores_superseded_copy_and_rechecks_latest(clipboard, monkeypatch):
    listener = travel_clipboard.TravelClipboard()
    clipboard.sequence += 1

    def replace_before_read():
        clipboard.sequence += 1
        clipboard.text = "/travel -1,-2"
        return clipboard.read()

    monkeypatch.setattr(travel_clipboard, "_read_travel_command", replace_before_read)
    assert listener.poll() is None
    monkeypatch.setattr(travel_clipboard, "_read_travel_command", clipboard.read)
    assert listener.poll() == "/travel -1,-2"
    assert listener.poll() is None


def test_standby_toolbar_takes_over_without_replaying_existing_copy(clipboard):
    first = travel_clipboard.TravelClipboard()
    standby = travel_clipboard.TravelClipboard()
    clipboard.sequence += 1
    assert standby.poll() is None
    assert first.poll() == "/travel 21,66"
    first.close()
    first.close()
    assert not first.is_current(clipboard.sequence)
    assert standby.poll() is None
    clipboard.sequence += 1
    assert first.poll() is None
    assert standby.poll() == "/travel 21,66"
    assert clipboard.reads == 2


def test_discard_and_revalidation_never_read_clipboard_text(clipboard):
    listener = travel_clipboard.TravelClipboard()
    clipboard.sequence += 1
    listener.discard_current()
    assert listener.poll() is None
    assert clipboard.reads == 0
    clipboard.sequence += 1
    assert listener.poll() == "/travel 21,66"
    selected = listener.sequence
    assert listener.is_current(selected)
    clipboard.sequence += 1
    assert not listener.is_current(selected)
    listener.discard_current()
    assert not listener.is_current(selected)
    assert clipboard.reads == 1


def test_reads_bounded_unicode_clipboard_memory(monkeypatch):
    commands = ["/travel 1,2", "/travel 1,2" + " " * 200 + "/invite Somebody"]
    for copied in commands:
        buf = ctypes.create_unicode_buffer(copied)
        unlocked = []
        monkeypatch.setattr(travel_clipboard, "user32", SimpleNamespace(
            IsClipboardFormatAvailable=lambda fmt: fmt == travel_clipboard.CF_UNICODETEXT,
            GetClipboardData=lambda _fmt: 100,
        ))
        monkeypatch.setattr(travel_clipboard, "kernel32", SimpleNamespace(
            GlobalSize=lambda _handle: ctypes.sizeof(buf),
            GlobalLock=lambda _handle: ctypes.addressof(buf),
            GlobalUnlock=unlocked.append,
        ))
        assert travel_clipboard._read_travel_command() == travel_clipboard.parse_travel_command(copied)
        assert unlocked == [100]
