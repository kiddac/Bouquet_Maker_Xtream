#!/usr/bin/python
# -*- coding: utf-8 -*-

"""Per-playlist-file storage, independent of the Enigma2 UI and active selection."""

import json
import os
import tempfile


def playlist_json_path(directory, filename):
    """Retain the legacy default store and the existing alternate-file naming."""
    filename = os.path.basename(filename)
    if filename == "playlists.txt":
        return os.path.join(directory, "bmx_playlists.json")
    return os.path.join(directory, os.path.splitext(filename)[0] + "-data.json")


def playlist_json_files(directory, active_path=None):
    """Find known stores, including files whose text source is not active now."""
    paths = [active_path] if active_path else []
    if os.path.isdir(directory):
        for filename in sorted(os.listdir(directory)):
            if filename == "bmx_playlists.json" or filename.endswith("-data.json"):
                paths.append(os.path.join(directory, filename))

    seen = set()
    result = []
    for path in paths:
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen and os.path.isfile(path):
            seen.add(key)
            result.append(path)
    return result


def read_playlist_json(path):
    """Read without deleting or rewriting corrupt saved settings."""
    if not os.path.getsize(path):
        return []
    with open(path, "r") as playlist_file:
        playlists = json.load(playlist_file)
    if not isinstance(playlists, list) or any(
            not isinstance(playlist, dict) or
            not isinstance(playlist.get("playlist_info"), dict)
            for playlist in playlists):
        raise ValueError("Invalid playlist store: %s" % path)
    return playlists


def load_playlist_stores(directory, active_path=None):
    """Return (source path, playlists) pairs; a bad store cannot erase others."""
    stores = []
    for path in playlist_json_files(directory, active_path):
        try:
            stores.append((path, read_playlist_json(path)))
        except (IOError, OSError, ValueError) as error:
            print("[BouquetMakerXtream] Unable to read playlist store %s: %s" % (path, error))
    return stores


def write_playlist_json(path, playlists):
    """Replace one store atomically rather than truncating its saved settings."""
    descriptor, temporary = tempfile.mkstemp(prefix=".bmx-playlists-", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(descriptor, "w") as playlist_file:
            json.dump(playlists, playlist_file, indent=4)
            playlist_file.flush()
            os.fsync(playlist_file.fileno())
        # os.rename replaces existing files on Python 2 receivers (POSIX).
        replace = getattr(os, "replace", os.rename)
        replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
