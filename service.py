# -*- coding: utf-8 -*-
"""Background service for script.arcticfuse.focus.

Records the last played library movie/episode as soon as playback starts, so
the record survives a forced CoreELEC reboot (``reboot -f``) that bypasses
Kodi's normal shutdown and database flush.
"""
import xbmc

from focus_store import (
    current_playback_item,
    load_last_played,
    log,
    save_record,
)


class FocusPlayer(xbmc.Player):
    """Playback callbacks belong to xbmc.Player, not xbmc.Monitor."""

    def __init__(self):
        xbmc.Player.__init__(self)
        self._last_record = None

    def onAVStarted(self):
        self.record()

    # Kodi's Python binding uses "onPlayBackStarted" (capital B); keep both
    # spellings so the callback fires across Kodi versions.
    def onPlayBackStarted(self):
        self.record()

    def onPlaybackStarted(self):
        self.record()

    def onPlayBackResumed(self):
        self.record()

    def onPlaybackResumed(self):
        self.record()

    def record(self):
        item = current_playback_item()
        if not item:
            return None
        key = (item.get('type'), item.get('id'))
        if key == self._last_record:
            return None
        record = save_record(item)
        if record:
            self._last_record = key
        return record

    def tick(self):
        """Catch playback started before the service was up (e.g. after reboot)."""
        item = current_playback_item()
        if not item:
            return
        key = (item.get('type'), item.get('id'))
        if key == self._last_record:
            return
        saved = load_last_played()
        saved_key = (saved.get('type'), saved.get('id')) if saved else None
        if key == saved_key:
            self._last_record = key
            return
        self.record()


def main():
    player = FocusPlayer()
    monitor = xbmc.Monitor()
    log('service started')
    player.tick()
    while not monitor.waitForAbort(5):
        player.tick()
    log('service stopped')


if __name__ == '__main__':
    main()
