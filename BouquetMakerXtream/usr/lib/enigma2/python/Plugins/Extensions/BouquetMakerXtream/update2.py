#!/usr/bin/python
# -*- coding: utf-8 -*-

from . import _
from . import parsem3u
from . import seriesparsem3u
from . import bouquet_globals as glob
from . import bouquetorder
from .playliststorage import load_playlist_stores, write_playlist_json
from . import globalfunctions as bmx
from .plugin import epgimporter, screenwidth, cfg, skin_directory, dir_etc, debugs

from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.ProgressBar import ProgressBar
from enigma import eTimer
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen

import os


def _safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


try:
    from urllib import quote
except:
    from urllib.parse import quote

try:
    from xml.dom import minidom
except:
    pass


class BmxUpdate(Screen):
    def __init__(self, session, runtype):
        Screen.__init__(self, session)
        self.session = session
        self.runtype = runtype

        if self.runtype == "manual":
            skin_path = os.path.join(skin_directory, cfg.skin.getValue())
            skin = os.path.join(skin_path, "progress.xml")
            with open(skin, "r") as f:
                self.skin = f.read()
        else:
            skin = """
                <screen name="Updater" position="0,0" size="1920,1080" backgroundColor="#ff000000" flags="wfNoBorder">
                    <ePixmap pixmap="/usr/lib/enigma2/python/Plugins/Extensions/BouquetMakerXtream/icons/plugin-icon.png" position="30,25" size="150,60" alphatest="blend" zPosition="4"  />
                    <eLabel position="180,30" size="360,50" backgroundColor="#10232323" transparent="0" zPosition="-1"/>
                    <widget name="status" position="210,30" size="300,50" font="Regular;24" foregroundColor="#ffffff" backgroundColor="#000000" valign="center" noWrap="1" transparent="1" zPosition="5" />
                </screen>"""

            if screenwidth.width() <= 1280:
                skin = """
                    <screen name="Updater" position="0,0" size="1280,720" backgroundColor="#ff000000" flags="wfNoBorder">
                        <ePixmap pixmap="/usr/lib/enigma2/python/Plugins/Extensions/BouquetMakerXtream/icons/plugin-icon_sd.png" position="20,16" size="100,40" alphatest="blend" zPosition="4" />
                        <eLabel position="120,20" size="240,32" backgroundColor="#10232323" transparent="0" zPosition="-1"/>
                        <widget name="status" position="140,20" size="200,32" font="Regular;16" foregroundColor="#ffffff" backgroundColor="#000000" valign="center" noWrap="1" transparent="1" zPosition="5" />
                    </screen>"""

            self.skin = skin

        self.setup_title = _("Building Bouquets")
        self.categories = []
        self["action"] = Label("")
        self["info"] = Label("")
        self["status"] = Label("")
        self["progress"] = ProgressBar()

        self.bouq = 0

        if self.runtype == "manual":
            self["action"] = Label(_("Building Bouquets..."))

        self["actions"] = ActionMap(["BMXActions"], {
            "red": self.void,
            "cancel": self.void,
        }, -2)

        self.loadPlaylistStores()

        # Also validate the active store: the update loader may have skipped it
        # if corrupt, which must not make its bouquets look deleted.
        bmx.reconcileGeneratedArtifacts(self.playlists_all, include_active_store=True)

        if self.bouquets:
            grouped_bouquets = []
            for bouquet in self.bouquets:
                playlist_name = bmx.safeName(bouquet["playlist_info"]["name"])
                grouped_bouquets.append(
                    "userbouquet.bouquetmakerxtream_" + str(playlist_name) + ".tv"
                )
            self.bouquet_order_saved = bouquetorder.save_bouquet_order(
                dir_etc,
                grouped_bouquets
            )
            self.looptimer = eTimer()
            try:
                self.looptimer_conn = self.looptimer.timeout.connect(self.bouquetLoop)
            except:
                self.looptimer.callback.append(self.bouquetLoop)
            self.looptimer.start(100, True)
        else:
            self.close()

    def loadPlaylistStores(self):
        # Keep ownership outside playlist dictionaries so no bookkeeping is
        # written to disk, and identical URLs in different stores stay separate.
        self.playlist_stores = load_playlist_stores(dir_etc, cfg.playlists_json.value)
        self.playlists_all = []
        self.playlist_sources = {}
        for path, playlists in self.playlist_stores:
            self.playlists_all.extend(playlists)
            for playlist in playlists:
                self.playlist_sources[id(playlist)] = (path, playlists)
        self.bouquets = [playlist for playlist in self.playlists_all
                         if playlist["playlist_info"].get("bouquet") is True]
        self.bouquets_len = len(self.bouquets)

    def void(self):
        pass

    def loopPlaylists(self):
        if self.bouq < self.bouquets_len:
            self.bouquetLoop()
        else:
            if self.runtype == "manual":
                try:
                    self.session.openWithCallback(self.done, MessageBox, str(len(self.bouquets)) + _(" Providers IPTV Updated"), MessageBox.TYPE_INFO, timeout=5)
                except:
                    self.done()
            else:
                self.done()

    def bouquetLoop(self):
        glob.current_playlist = self.bouquets[self.bouq]
        glob.get_series_failed = False

        self.bouquet_tv = False
        self.userbouquet = False
        self.total_count = 0
        self.unique_ref = 0
        self.progress_value = 0
        self.progress_range = 0

        self.playlist_info = glob.current_playlist["playlist_info"]
        self.settings = glob.current_playlist["settings"]
        self.data = glob.current_playlist["data"]
        self.original_name = glob.original_name
        self.name = bmx.safeName(self.playlist_info["name"])

        if self.playlist_info["playlist_type"] == "xtream":
            self.progress_range += (
                (2 * self.settings["show_live"]) +
                (2 * self.settings["show_vod"]) +
                (4 * self.settings["show_series"])
            )
        else:
            self.progress_range += 1
        self.start()

    def nextJob(self, actiontext, function):
        if debugs:
            print("*** nextJob ***", actiontext)
        self["action"].setText(actiontext)
        self.timer = eTimer()
        try:
            self.timer_conn = self.timer.timeout.connect(function)
        except:
            self.timer.callback.append(function)
        self.timer.start(50, True)

    def start(self):
        if self.runtype == "manual":
            self["progress"].setRange((0, self.progress_range))
            self["progress"].setValue(self.progress_value)

        self["status"].setText(_("Updating Playlist %d of %d") % (self.bouq + 1, self.bouquets_len))
        self.deleteExistingRefs()

        self.timer = eTimer()

        try:
            self.timer_conn = self.timer.timeout.connect(self.makeUrlList)
        except:
            try:
                self.timer.callback.append(self.makeUrlList)
            except:
                self.makeUrlList()
        self.timer.start(10, True)

    def deleteExistingRefs(self):
        with open("/etc/enigma2/bouquets.tv", "r+") as f:
            lines = f.readlines()
            f.seek(0)
            f.truncate()

            for line in lines:
                if "bouquetmakerxtream_live_" + str(self.name) + "_" in line:
                    continue
                if "bouquetmakerxtream_vod_" + str(self.name) + "_" in line:
                    continue
                if "bouquetmakerxtream_series_" + str(self.name) + "_" in line:
                    continue
                if "bouquetmakerxtream_" + str(self.name) + ".tv" in line:
                    continue

                f.write(line)

        bmx.purge("/etc/enigma2", "bouquetmakerxtream_live_" + str(self.name) + "_")
        bmx.purge("/etc/enigma2", "bouquetmakerxtream_vod_" + str(self.name) + "_")
        bmx.purge("/etc/enigma2", "bouquetmakerxtream_series_" + str(self.name) + "_")
        bmx.purge("/etc/enigma2", "bouquetmakerxtream_" + str(self.name))

        if epgimporter:
            bmx.purge("/etc/epgimport", "bouquetmakerxtream." + str(self.name))

    def makeUrlList(self):
        if self.playlist_info["playlist_type"] == "xtream":
            self.player_api = self.playlist_info["player_api"]
            self.xmltv_api = str(self.playlist_info["xmltv_api"])
            try:
                if "next_days" in self.settings and self.settings["next_days"] != "0":
                    self.xmltv_api = str(self.playlist_info["xmltv_api"]) + "&next_days=" + str(self.settings["next_days"])
            except:
                pass

            self.username = self.playlist_info["username"]
            self.password = self.playlist_info["password"]
            self.output = self.playlist_info["output"]

            self.live_categories_api = self.player_api + "&action=get_live_categories"
            self.vod_categories_api = self.player_api + "&action=get_vod_categories"
            self.series_categories_api = self.player_api + "&action=get_series_categories"

            self.live_streams_api = self.player_api + "&action=get_live_streams"
            self.vod_streams_api = self.player_api + "&action=get_vod_streams"
            self.series_streams_api = self.player_api + "&action=get_series"

            self.url_list = [[self.live_categories_api, 0], [self.live_streams_api, 3]]

            if self.settings.get("live_combine_categories", False):
                self.url_list = [[self.live_categories_api, 0], [self.live_streams_api + "&category_id=0", 3]]

            if self.settings["show_live"]:
                self.nextJob(_("Downloading live data..."), self.downloadXtreamLive)
            elif self.settings["show_vod"]:
                self.nextJob(_("Downloading VOD data..."), self.downloadXtreamVod)
            elif self.settings["show_series"]:
                self.nextJob(_("Downloading series data..."), self.downloadXtreamSeries)

        elif self.playlist_info["playlist_type"] == "external":
            self.external_url = self.playlist_info["full_url"]
            self.nextJob(_("Downloading external playlist..."), self.downloadExternal)

        elif self.playlist_info["playlist_type"] == "local":
            self.local_file = self.playlist_info["full_url"]
            self.nextJob(_("Loading local playlist..."), self.parseLocal)

        if self.playlist_info["playlist_type"] != "local":
            protocol = self.playlist_info["protocol"]
            domain = self.playlist_info["domain"]
            port = self.playlist_info["port"]
            self.host = protocol + domain + (":" + str(port) if port else "")
            self.host_encoded = quote(self.host)

        full_url = self.playlist_info["full_url"]
        for j in str(full_url):
            value = ord(j)
            self.unique_ref += value

    def downloadXtreamLive(self):
        if debugs:
            print("*** downloadXtreamLive ***")

        # self.level = 1
        self.live_categories = []
        self.live_streams = []

        self.url_list = [[self.live_categories_api, 0], [self.live_streams_api, 3]]

        for url in self.url_list:
            result = bmx.downloadXtreamApiCategory(url)

            category = result[0]
            response = result[1]

            if response:
                if category == 0:
                    self.live_categories = response

                elif category == 3:
                    response = (
                        {
                            "name": item.get("name") or "",
                            "stream_id": str(item.get("stream_id") or ""),
                            "stream_icon": item.get("stream_icon") or "",
                            "epg_channel_id": str(item.get("epg_channel_id") or ""),
                            "added": _safe_int(item.get("added"), 0),
                            "category_id": str(item.get("category_id") or ""),
                            "custom_sid": str(item.get("custom_sid") or ""),
                            "tv_archive": _safe_int(item.get("tv_archive"), 0),
                        }
                        for item in response
                        if item.get("name")
                        and item.get("stream_id")
                        and item.get("category_id")
                    )
                    self.live_streams = list(response)
                response = None

        self.progress_value += 1
        self["progress"].setValue(self.progress_value)
        self.nextJob(_("Processing live data..."), self.loadLive)

    def downloadXtreamVod(self):
        if debugs:
            print("*** downloadXtreamVod ***")

        # self.level = 1
        self.vod_categories = []
        self.vod_streams = []

        self.url_list = [[self.vod_categories_api, 1], [self.vod_streams_api, 4]]

        for url in self.url_list:
            result = bmx.downloadXtreamApiCategory(url)

            category = result[0]
            response = result[1]

            if response:
                if category == 1:
                    self.vod_categories = response
                elif category == 4:
                    response = (
                        {
                            "name": item.get("name") or "",
                            "stream_id": str(item.get("stream_id") or ""),
                            "added": _safe_int(item.get("added"), 0),
                            "category_id": str(item.get("category_id") or ""),
                            "container_extension": str(item.get("container_extension") or "")
                        }
                        for item in response
                        if item.get("name")
                        and item.get("stream_id")
                        and item.get("category_id")
                        and item.get("container_extension")
                    )
                    self.vod_streams = list(response)

                response = None

        self.progress_value += 1
        self["progress"].setValue(self.progress_value)
        self.nextJob(_("Processing VOD data..."), self.loadVod)

    def downloadXtreamSeries(self):
        if debugs:
            print("*** downloadXtreamSeries ***")

        self.series_categories = []
        self.series_streams = []

        self.url_list = [[self.series_categories_api, 2], [self.series_streams_api, 5]]

        for url in self.url_list:
            result = bmx.downloadXtreamApiCategory(url)

            category = result[0]
            response = result[1]

            if response:
                if category == 2:
                    self.series_categories = response

                elif category == 5:
                    response = (
                        {
                            "name": item.get("name") or "",
                            "series_id": str(item.get("series_id") or ""),
                            "last_modified": _safe_int(item.get("last_modified"), 0),
                            "category_id": str(item.get("category_id") or "")
                        }
                        for item in response
                        if item.get("name")
                        and item.get("series_id")
                        and item.get("category_id")
                    )
                    self.series_streams = list(response)
                response = None

        self.progress_value += 1
        self["progress"].setValue(self.progress_value)
        self.nextJob(_("Downloading series get.php file..."), self.loadSeries)

    def downloadExternal(self):
        if debugs:
            print("*** downloadExternal ***")

        response = bmx.downloadM3U8File(self.external_url)

        if response:
            self.parseFullM3u8Data(response)
            response = None

        self.progress_value += 1
        self["progress"].setValue(self.progress_value)
        self.nextJob(_("Processing external data..."), self.loadLive)

    def parseLocal(self):
        if debugs:
            print("*** parseLocal (load local file) ***")

        # Build the full local file path
        local_path = os.path.join(dir_etc, self.local_file)

        # Check if the file exists before reading
        if os.path.exists(local_path):
            try:
                with open(local_path, "r") as f:
                    response = f.read()
                if response:
                    self.parseFullM3u8Data(response)
                    response = None
            except Exception as e:
                if debugs:
                    print("Error reading local file:", e)
        else:
            if debugs:
                print("Local file not found:", local_path)

        self.nextJob(_("Processing local data..."), self.loadLive)

    def parseFullM3u8Data(self, response=None):
        if debugs:
            print("*** parseFullM3u8Data ***")

        # --- Step 1: Parse the playlist streams ---
        self.live_streams, self.vod_streams, self.series_streams = parsem3u.parseM3u8Playlist(response)

        # --- Step 2: Build categories ---
        if debugs:
            print("*** Building M3U8 categories ***")

        live_cats = set()
        vod_cats = set()
        series_cats = set()

        self.live_categories = []
        self.vod_categories = []
        self.series_categories = []

        for x in self.live_streams:
            cat_name = str(x[2])
            if cat_name not in live_cats:
                live_cats.add(cat_name)
                self.live_categories.append({"category_id": cat_name, "category_name": cat_name})

        for x in self.vod_streams:
            cat_name = str(x[2])
            if cat_name not in vod_cats:
                vod_cats.add(cat_name)
                self.vod_categories.append({"category_id": cat_name, "category_name": cat_name})

        for x in self.series_streams:
            cat_name = str(x[2])
            if cat_name not in series_cats:
                series_cats.add(cat_name)
                self.series_categories.append({"category_id": cat_name, "category_name": cat_name})

        # --- Step 3: Build JSON-style stream lists ---
        if debugs:
            print("*** Building M3U8 stream JSON data ***")

        self.live_streams = [
            {
                "epg_channel_id": str(x[0]),
                "stream_icon": str(x[1]),
                "category_id": str(x[2]),
                "name": str(x[3]),
                "source": str(x[4]),
                "stream_id": str(x[5]),
                "added": 0
            }
            for x in self.live_streams
        ]

        self.vod_streams = [
            {
                "stream_icon": str(x[1]),
                "category_id": str(x[2]),
                "name": str(x[3]),
                "source": str(x[4]),
                "stream_id": str(x[5]),
                "added": 0
            }
            for x in self.vod_streams
        ]

        self.series_streams = [
            {
                "stream_icon": str(x[1]),
                "category_id": str(x[2]),
                "name": str(x[3]),
                "source": str(x[4]),
                "series_id": str(x[5]),
                "added": 0
            }
            for x in self.series_streams
        ]

        if debugs:
            print("*** M3U8 parsing complete ***")

    def loadLive(self):
        if debugs:
            print("*** loadLive ***")

        self.live_stream_data = []

        if glob.current_playlist["settings"]["show_live"] and self.live_categories and self.live_streams:
            self.clearCaches()
            stream_type = self.settings["live_type"]

            if self.settings["live_category_order"] == "alphabetical":
                self.live_categories.sort(key=lambda k: k["category_name"].lower())

            if self.settings["live_stream_order"] == "alphabetical":
                self.live_streams.sort(key=lambda x: x["name"].lower())

            elif self.settings["live_stream_order"] == "added":
                self.live_streams.sort(key=lambda x: _safe_int(x.get("added"), 0), reverse=True)

            # Convert to sets for faster membership testing
            live_categories_hidden = set(self.data["live_categories_hidden"])
            live_streams_hidden = set(self.data["live_streams_hidden"])

            for channel in self.live_streams:
                category_id = str(channel.get("category_id") or "")
                name = channel.get("name") or ""
                name = name.replace(":", "").replace('"', "").replace('•', "-").strip("- ").strip()
                stream_id = str(channel.get("stream_id") or "")

                if str(category_id) in live_categories_hidden or str(stream_id) in live_streams_hidden:
                    continue

                try:
                    stream_id = int(stream_id)
                except:
                    continue

                catchup = _safe_int(channel.get("tv_archive"), 0)

                if cfg.catchup.value and catchup == 1:
                    name = str(cfg.catchup_prefix.value) + str(name)

                try:
                    bouquet_id1 = int(stream_id) // 65535
                    bouquet_id2 = int(stream_id) - int(bouquet_id1 * 65535)
                except:
                    continue

                service_ref = "1:0:1:" + str(format(bouquet_id1, "x")) + ":" + str(format(bouquet_id2, "x")) + ":" + str(format(self.unique_ref, "x")) + ":0:0:0:0:http%3a//example.m3u8"
                custom_sid = ":0:1:" + str(format(bouquet_id1, "x")) + ":" + str(format(bouquet_id2, "x")) + ":" + str(format(self.unique_ref, "x")) + ":0:0:0:0:"

                custom_sid_from_channel = str(channel.get("custom_sid") or "")
                if custom_sid_from_channel not in ("null", "None", "0", ":0:0:0:0:0:0:0:0:0:") and len(custom_sid_from_channel) > 16 and custom_sid_from_channel.count(":") >= 6:
                    custom_sid = custom_sid_from_channel
                    if custom_sid[0].isdigit():
                        custom_sid = custom_sid[1:]

                    service_ref = str(":".join(custom_sid.split(":")[:7])) + ":0:0:0:http%3a//example.m3u8"

                xml_str = ""
                channel_id = channel.get("epg_channel_id", "")

                if channel_id:
                    channel_id = channel_id.replace("&", "&amp;")
                    xml_str = '\t<channel id="' + str(channel_id) + '">' + str(service_ref) + "</channel><!-- " + str(name) + " -->\n"

                bouquet_string = ""

                if self.playlist_info["playlist_type"] == "xtream":
                    bouquet_string += "#SERVICE " + str(stream_type) + str(custom_sid) + str(self.host_encoded) + "/live/" + str(self.username) + "/" + str(self.password) + "/" + str(stream_id) + "." + str(self.output) + ":" + str(name) + "\n"
                else:
                    source = quote(channel.get("source", ""))
                    bouquet_string += "#SERVICE " + str(stream_type) + str(custom_sid) + str(source) + ":" + str(name) + "\n"

                self.live_stream_data.append({
                    "category_id": str(category_id),
                    "xml_str": str(xml_str),
                    "bouquet_string": bouquet_string,
                    "name": str(name),
                    "added": _safe_int(channel.get("added"), 0)
                })

            if self.live_stream_data:

                if cfg.groups.value and not self.bouquet_tv:
                    self.buildBouquetTvGroupedFile()

                bouquet_tv_string = ""

                if cfg.groups.value and not self.userbouquet:
                    bouquet_tv_string += "#NAME " + str(self.playlist_info["name"]) + "\n"

                bouquet_filename = ""

                # Create dictionary for faster category lookups (reduces repeated scans)
                cat_map = {}
                for stream in self.live_stream_data:
                    cat_id = stream["category_id"]
                    if cat_id not in cat_map:
                        cat_map[cat_id] = []
                    cat_map[cat_id].append(stream)

                if self.settings.get("live_combine_categories", False):
                    selected_category_ids = set()
                    for category in self.live_categories:
                        category_id = str(category.get("category_id", ""))
                        if category_id and category_id not in live_categories_hidden and category_id in cat_map:
                            selected_category_ids.add(category_id)

                    all_streams = []
                    for stream in self.live_stream_data:
                        if stream["category_id"] in selected_category_ids:
                            all_streams.append(stream)

                    if all_streams:
                        if cfg.groups.value:
                            bouquet_filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_" + str(self.name) + ".tv"
                            bouquet = "subbouquet"
                            self.userbouquet = True
                        else:
                            bouquet_filename = "/etc/enigma2/bouquets.tv"
                            bouquet = "userbouquet"

                        bouquet_tv_string += '#SERVICE 1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "' + bouquet + ".bouquetmakerxtream_live_" + str(self.name) + "_ALL.tv\" ORDER BY bouquet\n"

                        with open(bouquet_filename, "a+") as f:
                            f.write(str(bouquet_tv_string))

                        bouquet_title = self.name + "_ALL"
                        self.total_count += 1
                        if self.settings["prefix_name"] and not cfg.groups.value:
                            output_string = "#NAME " + self.name + " - Live All\n"
                        else:
                            output_string = "#NAME Live All\n"

                        for stream in all_streams:
                            output_string += stream["bouquet_string"]

                        if cfg.groups.value:
                            combined_filename = "/etc/enigma2/subbouquet.bouquetmakerxtream_live_" + str(bouquet_title) + ".tv"
                        else:
                            combined_filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_live_" + str(bouquet_title) + ".tv"

                        with open(combined_filename, "w+") as f:
                            f.write(output_string)
                else:
                    for category in self.live_categories:
                        category_id = category.get("category_id", "")

                        if not category_id or str(category_id) in live_categories_hidden or str(category_id) not in cat_map:
                            continue

                        if cfg.groups.value:
                            bouquet_filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_" + str(self.name) + ".tv"
                            bouquet = "subbouquet"
                            self.userbouquet = True
                        else:
                            bouquet_filename = "/etc/enigma2/bouquets.tv"
                            bouquet = "userbouquet"

                        bouquet_tv_string += '#SERVICE 1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "' + bouquet + ".bouquetmakerxtream_live_" + str(self.name) + "_" + bmx.safeName(category["category_name"]) + '.tv" ORDER BY bouquet\n'

                    if bouquet_filename:
                        with open(bouquet_filename, "a+") as f:
                            f.write(str(bouquet_tv_string))

                        for category in self.live_categories:
                            category_id = category.get("category_id", "")

                            if not category_id or str(category_id) in live_categories_hidden or str(category_id) not in cat_map:
                                continue

                            bouquet_title = self.name + "_" + bmx.safeName(category["category_name"])
                            self.total_count += 1
                            output_string = ""

                            if self.settings["prefix_name"] and not cfg.groups.value:
                                output_string += "#NAME " + self.name + " - " + category["category_name"] + "\n"
                            else:
                                output_string += "#NAME " + category["category_name"] + "\n"

                            for stream in cat_map[str(category_id)]:
                                output_string += stream["bouquet_string"]

                            if cfg.groups.value:
                                bouquet_filename = "/etc/enigma2/subbouquet.bouquetmakerxtream_live_" + str(bouquet_title) + ".tv"
                            else:
                                bouquet_filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_live_" + str(bouquet_title) + ".tv"

                            with open(bouquet_filename, "w+") as f:
                                f.write(output_string)
