#!/usr/bin/python
# -*- coding: utf-8 -*-

from os import linesep, stat, system
from os.path import exists, isfile, join

from enigma import eTimer

# Enigma2 components
from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.ProgressBar import ProgressBar
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen

from . import _, bouquet_globals as glob, bouquetorder, globalfunctions as bmx, parsem3u, seriesparsem3u
from .playliststorage import playlist_json_files, read_playlist_json, write_playlist_json
from .plugin import cfg, debugs, dir_etc, epgimporter, playlists_json, pythonVer, screenwidth, skin_directory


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


class PlaylistUpdateMixin(object):
	"""Run the bouquet builder for all providers, keeping their stores separate."""

	def loadPlaylistStores(self):
		self.playlists_all = []
		self.playlist_sources = {}
		self.bouquets = []
		self.updatedCount = 0
		complete = True
		try:
			paths = playlist_json_files(dir_etc, playlists_json)
		except (IOError, OSError) as error:
			print("[BouquetMakerXtream] Unable to list playlist stores: %s" % error)
			paths = []
		for path in paths:
			try:
				playlists = read_playlist_json(path)
			except (IOError, OSError, ValueError) as error:
				print("[BouquetMakerXtream] Unable to read playlist store %s: %s" % (path, error))
				complete = False
				continue
			self.playlists_all.extend(playlists)
			for playlist in playlists:
				info = playlist["playlist_info"]
				if not isinstance(info.get("name"), (str, type(u""))) or not info["name"].strip():
					complete = False
					continue
				if info.get("bouquet") is not True or info.get("playlist_type") not in ("xtream", "external", "local"):
					continue
				settings = playlist.get("settings")
				if not info.get("full_url") or not isinstance(settings, dict) or not isinstance(playlist.get("data"), dict):
					continue
				if info["playlist_type"] == "xtream" and not all(key in info for key in ("player_api", "xmltv_api", "username", "password", "output", "protocol", "domain", "port")):
					continue
				# Without a selected section there is no next job to finish the update.
				sections = ("show_live", "show_vod", "show_series")
				if not all(key in settings for key in sections) or not any(settings[key] for key in sections):
					continue
				self.bouquets.append(playlist)
				# Different files may contain the same provider URL.
				self.playlist_sources[id(playlist)] = (path, playlists)
		self.bouquets_len = len(self.bouquets)
		# Missing ownership information must never trigger bouquet removal.
		if complete and self.playlists_all:
			bmx.reconcileGeneratedArtifacts(self.playlists_all)

	def updateJson(self):
		playlist = self.bouquets[self.bouq]
		path, playlists = self.playlist_sources[id(playlist)]
		for key in ("live_categories", "vod_categories", "series_categories", "live_streams", "vod_streams", "series_streams"):
			playlist["data"][key] = []
		write_playlist_json(path, playlists)

	def finished(self):
		try:
			self.updateJson()
			self.updatedCount += 1
		except (IOError, OSError, ValueError) as error:
			print("[BouquetMakerXtream] Unable to save playlist store: %s" % error)
		self.clearCaches()
		self.nextPlaylist()

	def nextPlaylist(self):
		self.bouq += 1
		self.loopPlaylists()

	def loopPlaylists(self):
		if self.bouq < self.bouquets_len:
			self.bouquetLoop()
		elif self.runtype == "manual":
			try:
				self.session.openWithCallback(self.done, MessageBox, str(self.updatedCount) + _(" Providers IPTV Updated"), MessageBox.TYPE_INFO, timeout=5)
			except RuntimeError:
				self.done()
		else:
			self.done()

	def done(self, answer=None):
		try:
			if self.bouquet_order_saved:
				bouquetorder.restore_bouquet_order(dir_etc)
			bmx.refreshBouquets()
		finally:
			self.close()

	def prepareXtreamUpdate(self, categories, streams):
		# Keep the existing bouquets if the first enabled section could not be loaded.
		if not categories or not streams:
			self.nextPlaylist()
			return False
		self.deleteExistingRefs()
		return True

	def downloadExternal(self):
		self.updateM3u(self.external_url)

	def parseLocal(self):
		# The parser reads local files from the configured playlist directory.
		self.updateM3u()

	def updateM3u(self, url=None):
		try:
			response = bmx.downloadM3U8File(url) if url is not None else None
			if url is not None and not response:
				self.nextPlaylist()
				return
			self.parseFullM3u8Data(response)
		except (IOError, OSError, ValueError, TypeError, LookupError, AttributeError) as error:
			print("[BouquetMakerXtream] Unable to load playlist (%s)." % type(error).__name__)
			self.nextPlaylist()
			return

		if not (self.live_streams or self.vod_streams or self.series_streams):
			self.nextPlaylist()
			return
		self.deleteExistingRefs()
		self.nextJob(_("Processing live data..."), self.loadLive)


class BmxUpdate(PlaylistUpdateMixin, Screen):
    def __init__(self, session, runtype):
        Screen.__init__(self, session)
        self.session = session
        self.runtype = runtype

        if self.runtype == "manual":
            skin_path = join(skin_directory, cfg.skin.getValue())
            skin = join(skin_path, "progress.xml")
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

        if self.bouquets:
            grouped_bouquets = []
            for bouquet in self.bouquets:
                playlist_name = bmx.safeName(bouquet["playlist_info"]["name"])
                grouped_bouquets.append(
                    "userbouquet.bouquetmakerxtream_" + playlist_name + ".tv"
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

    def void(self):
        pass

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
        if pythonVer == 2:
            self.name = self.name.encode("utf-8")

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
            self.nextJob(_("Loading local playlist..."), self.parseLocal)

        if self.playlist_info["playlist_type"] == "xtream":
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

        if not self.prepareXtreamUpdate(self.live_categories, self.live_streams):
            return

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

        if not self.settings["show_live"] and not self.prepareXtreamUpdate(self.vod_categories, self.vod_streams):
            return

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

        if not self.settings["show_live"] and not self.settings["show_vod"] and not self.prepareXtreamUpdate(self.series_categories, self.series_streams):
            return

        self.progress_value += 1
        self["progress"].setValue(self.progress_value)
        self.nextJob(_("Downloading series get.php file..."), self.loadSeries)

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

                # Free up memory once finished
                cat_map.clear()

        self.progress_value += 1
        self["progress"].setValue(self.progress_value)

        # Continue to next section
        if self.playlist_info["playlist_type"] == "xtream":
            if self.live_categories and epgimporter and self.live_stream_data:
                self.buildXmltvSource()
            self.live_categories = []
            self.live_streams = []
            self.live_stream_data = []
            if self.settings["show_vod"]:
                self.nextJob(_("Downloading VOD data..."), self.downloadXtreamVod)
            elif self.settings["show_series"]:
                self.nextJob(_("Downloading series data..."), self.downloadXtreamSeries)
            else:
                self.finished()
                return
        else:
            self.live_categories = []
            self.live_streams = []
            self.live_stream_data = []
            if self.settings["show_vod"]:
                self.nextJob(_("Process VOD data..."), self.loadVod)
            elif self.settings["show_series"]:
                self.nextJob(_("Processing series data..."), self.loadSeries)
            else:
                self.finished()
                return

    def loadVod(self):
        if debugs:
            print("*** loadVod ***")

        self.vod_stream_data = []

        if glob.current_playlist["settings"]["show_vod"] and self.vod_categories and self.vod_streams:

            self.clearCaches()
            stream_type = self.settings["vod_type"]

            if self.settings["vod_category_order"] == "alphabetical":
                self.vod_categories.sort(key=lambda k: k["category_name"].lower())

            if self.settings["vod_stream_order"] == "alphabetical":
                self.vod_streams.sort(key=lambda x: x["name"].lower())

            elif self.settings["vod_stream_order"] == "added":
                self.vod_streams.sort(key=lambda x: _safe_int(x.get("added"), 0), reverse=True)

            # Convert to sets for faster membership testing
            vod_categories_hidden = set(self.data["vod_categories_hidden"])
            vod_streams_hidden = set(self.data["vod_streams_hidden"])

            for channel in self.vod_streams:
                category_id = str(channel.get("category_id") or "")
                name = channel.get("name") or ""
                name = name.replace(":", "").replace('"', "").replace('•', "-").strip("- ").strip()
                stream_id = str(channel.get("stream_id") or "")

                if str(category_id) in vod_categories_hidden or str(stream_id) in vod_streams_hidden:
                    continue

                try:
                    stream_id = int(stream_id)
                except:
                    continue

                try:
                    bouquet_id1 = int(stream_id) // 65535
                    bouquet_id2 = int(stream_id) - int(bouquet_id1 * 65535)
                except:
                    continue

                custom_sid = ":0:1:" + str(format(bouquet_id1, "x")) + ":" + str(format(bouquet_id2, "x")) + ":" + str(format(self.unique_ref, "x")) + ":0:0:0:0:"
                bouquet_string = ""

                if self.playlist_info["playlist_type"] == "xtream":
                    extension = channel["container_extension"]
                    bouquet_string += "#SERVICE " + str(stream_type) + str(custom_sid) + str(self.host_encoded) + "/movie/" + str(self.username) + "/" + str(self.password) + "/" + str(stream_id) + "." + str(extension) + ":" + str(name) + "\n"
                else:
                    source = quote(channel.get("source", ""))
                    bouquet_string += "#SERVICE " + str(stream_type) + str(custom_sid) + str(source) + ":" + str(name) + "\n"

                self.vod_stream_data.append({
                    "category_id": str(category_id),
                    "bouquet_string": bouquet_string,
                    "name": str(name),
                    "added": _safe_int(channel.get("added"), 0)
                })

            if self.vod_stream_data:

                if cfg.groups.value and not self.bouquet_tv:
                    self.buildBouquetTvGroupedFile()

                bouquet_tv_string = ""

                if cfg.groups.value and not self.userbouquet:
                    bouquet_tv_string += "#NAME " + str(self.playlist_info["name"]) + "\n"

                bouquet_filename = ""

                # Create dictionary for faster category lookups (reduces repeated scans)
                cat_map = {}
                for stream in self.vod_stream_data:
                    cat_id = stream["category_id"]
                    if cat_id not in cat_map:
                        cat_map[cat_id] = []
                    cat_map[cat_id].append(stream)

                for category in self.vod_categories:
                    category_id = category.get("category_id", "")

                    if not category_id or str(category_id) in vod_categories_hidden or str(category_id) not in cat_map:
                        continue

                    if cfg.groups.value:
                        bouquet_filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_" + str(self.name) + ".tv"
                        bouquet = "subbouquet"
                        self.userbouquet = True
                    else:
                        bouquet_filename = "/etc/enigma2/bouquets.tv"
                        bouquet = "userbouquet"

                    bouquet_tv_string += '#SERVICE 1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "' + bouquet + ".bouquetmakerxtream_vod_" + str(self.name) + "_" + bmx.safeName(category["category_name"]) + '.tv" ORDER BY bouquet\n'

                if bouquet_filename:
                    with open(bouquet_filename, "a+") as f:
                        f.write(str(bouquet_tv_string))

                    for category in self.vod_categories:
                        category_id = category.get("category_id", "")

                        if not category_id or str(category_id) in vod_categories_hidden or str(category_id) not in cat_map:
                            continue

                        bouquet_title = self.name + "_" + bmx.safeName(category["category_name"])
                        self.total_count += 1
                        output_string = ""

                        if self.settings["prefix_name"] and not cfg.groups.value:
                            output_string += "#NAME " + self.name + " VOD - " + category["category_name"] + "\n"
                        else:
                            output_string += "#NAME " + "VOD - " + category["category_name"] + "\n"

                        for stream in cat_map[str(category_id)]:
                            output_string += stream["bouquet_string"]

                        if cfg.groups.value:
                            bouquet_filename = "/etc/enigma2/subbouquet.bouquetmakerxtream_vod_" + str(bouquet_title) + ".tv"
                        else:
                            bouquet_filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_vod_" + str(bouquet_title) + ".tv"

                        with open(bouquet_filename, "w+") as f:
                            f.write(output_string)

                # Free up memory once finished
                self.vod_categories = []
                self.vod_streams = []
                self.vod_stream_data = []
                cat_map.clear()

        self.progress_value += 1
        self["progress"].setValue(self.progress_value)

        if self.playlist_info["playlist_type"] == "xtream":
            if self.settings["show_series"]:
                self.nextJob(_("Downloading series data..."), self.downloadXtreamSeries)
            else:
                self.finished()
                return
        else:
            if self.settings["show_series"]:
                self.nextJob(_("Processing series data..."), self.loadSeries)
            else:
                self.finished()
                return

    """
    def loadSeries(self):
        if debugs:
            print("*** loadSeries ***")

        self.series_stream_data = []

        if glob.current_playlist["settings"]["show_series"] and self.series_categories and self.series_streams:
            self.clearCaches()
            # stream_type = self.settings["vod_type"]

            if self.settings["vod_category_order"] == "alphabetical":
                self.series_categories.sort(key=lambda k: k["category_name"].lower())

            # Convert to sets for faster membership testing
            series_categories_hidden = set(self.data["series_categories_hidden"])

            for category in self.series_categories:
                category_id = category.get("category_id", "")
                name = category.get("category_name", "")

                if not category_id or not name or str(category_id) in series_categories_hidden:
                    continue

        self.progress_value += 1
        self["progress"].setValue(self.progress_value)

        if self.playlist_info["playlist_type"] == "xtream":
            geturl = str(self.host) + "/get.php?username=" + str(self.username) + "&password=" + str(self.password) + "&type=m3u_plus&output=" + str(self.output)

            response = bmx.downloadM3U8File(geturl)

            if not response:
                glob.get_series_failed = True
                self.finished()
                return

            if response:
                self.series_streams = seriesparsem3u.parseM3u8Playlist(response)
                response = None
                self.nextJob(_("Processing series data..."), self.processSeries)
            else:
                print("***  xtream series failed ***")
                self.finished()
                return
        else:
            self.nextJob(_("Processing series data..."), self.processSeries)
            """

    def loadSeries(self):
        if debugs:
            print("*** loadSeries ***")

        if not (glob.current_playlist["settings"]["show_series"] and self.series_categories):
            self.finished()
            return

        self.clearCaches()

        # sort like original
        if self.settings["vod_category_order"] == "alphabetical":
            self.series_categories.sort(key=lambda k: k["category_name"].lower())

        # normalised hidden category names
        self.series_categories_hidden = set(
            str(x).strip().lower() for x in self.data.get("series_categories_hidden", [])
        )

        # hidden streams
        self.series_streams_hidden = set(self.data.get("series_streams_hidden", []))

        # track used categories (store original name)
        self.used_series_categories = set()

        if self.playlist_info["playlist_type"] == "xtream":

            geturl = str(self.host) + "/get.php?username=" + str(self.username) + "&password=" + str(self.password) + "&type=m3u_plus&output=" + str(self.output)

            lines = bmx.downloadM3U8Lines(geturl)

            if not lines:
                glob.get_series_failed = True
                self.finished()
                return

            try:
                first_item = next(lines)

            except StopIteration:
                # empty playlist
                if debugs:
                    print("*** Series empty response ***")
                glob.get_series_failed = True
                self.finished()
                return

            except Exception as e:
                if debugs:
                    print("Series load failed:", e)
                glob.get_series_failed = True
                self.finished()
                return

            def chain_first(first, rest):
                yield first
                for item in rest:
                    yield item

            try:
                self.series_generator = seriesparsem3u.parseM3u8Stream(
                    chain_first(first_item, lines)
                )
                self.series_cat_buffers = {}
                self.series_count = 0

                self.nextJob(_("Processing series data..."), self.processSeriesChunk)

            except Exception as e:
                if debugs:
                    print("Series parsing failed:", e)
                glob.get_series_failed = True
                self.finished()
                return

        else:
            self.nextJob(_("Processing series data..."), self.processSeries)

    def processSeriesChunk(self):
        if debugs:
            print("*** processSeriesChunk ***")

        stream_type = self.settings["vod_type"]

        CHUNK_SIZE = 250
        processed = 0

        try:
            while processed < CHUNK_SIZE:

                channel = next(self.series_generator)

                # Cooperative yield marker from the streaming parser.
                if channel is None:
                    self._scheduleSeriesChunk()
                    return

                self.series_count += 1
                processed += 1

                category_name = str(channel.get("category_id", "")).strip()
                category_key = category_name.lower()

                name = channel.get("name") or ""
                source = channel.get("source", "")

                # correct filtering (name-based)
                if not category_name:
                    continue

                if category_key in self.series_categories_hidden:
                    continue

                if not name or not source:
                    continue

                if source in self.series_streams_hidden:
                    continue

                name = name.replace(":", "").replace('"', "").replace('•', "-").strip("- ").strip()

                try:
                    stream_id = abs(hash(source))
                    bouquet_id1 = stream_id // 65535
                    bouquet_id2 = stream_id - int(bouquet_id1 * 65535)
                except:
                    continue

                custom_sid = ":0:1:%x:%x:%x:0:0:0:0:" % (
                    bouquet_id1,
                    bouquet_id2,
                    self.unique_ref
                )

                bouquet_string = "#SERVICE %s%s%s:%s\n" % (
                    stream_type,
                    custom_sid,
                    quote(source),
                    name
                )

                # track used category (original name)
                self.used_series_categories.add(category_name)

                if category_name not in self.series_cat_buffers:
                    self.series_cat_buffers[category_name] = []

                self.series_cat_buffers[category_name].append(bouquet_string)

                # flush buffer
                if len(self.series_cat_buffers[category_name]) >= 2000:
                    self._writeSeriesCategory(category_name, self.series_cat_buffers[category_name])
                    self.series_cat_buffers[category_name] = []

            self._scheduleSeriesChunk()

        except StopIteration:

            # flush remaining
            for category_name, buffer in self.series_cat_buffers.items():
                if buffer:
                    self._writeSeriesCategory(category_name, buffer)

            self._finaliseSeriesFiles()

    def _scheduleSeriesChunk(self):
        """Return control to the UI before processing the next series chunk."""
        self["action"].setText("Processing series: %d" % self.series_count)
        self.timer = eTimer()
        try:
            self.timer_conn = self.timer.timeout.connect(self.processSeriesChunk)
        except:
            self.timer.callback.append(self.processSeriesChunk)
        self.timer.start(5, True)

    def _writeSeriesCategory(self, category_name, buffer):
        safe_cat = bmx.safeName(category_name)
        bouquet_title = self.name + "_" + safe_cat

        if cfg.groups.value:
            filename = "/etc/enigma2/subbouquet.bouquetmakerxtream_series_" + str(bouquet_title) + ".tv"
        else:
            filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_series_" + str(bouquet_title) + ".tv"

        if not exists(filename):

            output_string = ""

            if self.settings["prefix_name"] and not cfg.groups.value:
                output_string += "#NAME " + self.name + " Series - " + category_name + "\n"
            else:
                output_string += "#NAME Series - " + category_name + "\n"

            with open(filename, "w") as f:
                f.write(output_string)

            self.total_count += 1

        with open(filename, "a+") as f:
            for line in buffer:
                f.write(line)

    def _finaliseSeriesFiles(self):
        if debugs:
            print("*** finaliseSeriesFiles ***")

        if cfg.groups.value and not self.bouquet_tv:
            self.buildBouquetTvGroupedFile()

        bouquet_tv_string = ""

        if cfg.groups.value and not self.userbouquet:
            bouquet_tv_string += "#NAME " + str(self.playlist_info["name"]) + "\n"

        bouquet_filename = ""

        for category in self.series_categories:
            category_name = str(category.get("category_name", "")).strip()
            category_key = category_name.lower()

            if not category_name:
                continue

            # correct hidden filtering
            if category_key in self.series_categories_hidden:
                continue

            # only include categories we actually wrote
            if category_name not in self.used_series_categories:
                continue

            if cfg.groups.value:
                bouquet_filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_" + str(self.name) + ".tv"
                bouquet = "subbouquet"
                self.userbouquet = True
            else:
                bouquet_filename = "/etc/enigma2/bouquets.tv"
                bouquet = "userbouquet"

            bouquet_tv_string += (
                '#SERVICE 1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "' +
                bouquet + ".bouquetmakerxtream_series_" +
                str(self.name) + "_" +
                bmx.safeName(category_name) +
                '.tv" ORDER BY bouquet\n'
            )

        if bouquet_filename:
            with open(bouquet_filename, "a+") as f:
                f.write(str(bouquet_tv_string))

        self.clearCaches()
        self.finished()

    def processSeries(self):
        if debugs:
            print("*** processSeries ***")

        if self.settings["vod_stream_order"] == "alphabetical":
            self.series_streams.sort(key=lambda x: (x.get("name") or "").lower())

        elif self.settings["vod_stream_order"] == "added":
            self.series_streams.sort(key=lambda x: _safe_int(x.get("added"), 0), reverse=True)

        BATCH_SIZE = 20000
        stream_type = self.settings["vod_type"]

        def process_stream_batch(streams_batch):
            batch_data = []
            for channel in streams_batch:

                category_id = str(channel.get("category_id") or "")
                name = channel.get("name") or ""
                name = name.replace(":", "").replace('"', "").replace('•', "-").strip("- ").strip()
                stream_id = str(channel.get("series_id") or "")

                if not category_id or not name:
                    continue

                try:
                    stream_id = int(stream_id)
                except:
                    continue

                try:
                    bouquet_id1 = int(stream_id) // 65535
                    bouquet_id2 = int(stream_id) - int(bouquet_id1 * 65535)
                except:
                    continue

                custom_sid = ":0:1:" + str(format(bouquet_id1, "x")) + ":" + str(format(bouquet_id2, "x")) + ":" + str(format(self.unique_ref, "x")) + ":0:0:0:0:"
                bouquet_string = ""

                source = quote(channel.get("source", ""))
                bouquet_string += "#SERVICE " + str(stream_type) + str(custom_sid) + str(source) + ":" + str(name) + "\n"

                batch_data.append({
                    "category_id": str(category_id),
                    "bouquet_string": bouquet_string,
                    "name": str(name),
                    "added": _safe_int(channel.get("added"), 0)
                })
            return batch_data

        # Process all streams in manageable batches
        total_streams = len(self.series_streams)
        all_series_data = []

        for batch_start in range(0, total_streams, BATCH_SIZE):
            batch_end = min(batch_start + BATCH_SIZE, total_streams)
            batch = self.series_streams[batch_start:batch_end]
            batch_data = process_stream_batch(batch)
            all_series_data.extend(batch_data)

            # Clear memory between batches
            if batch_start % 200 == 0:  # Clear memory every 2 batches
                self.clearCaches()

        self.series_stream_data = all_series_data
        self.createSeriesBouquets()

    def createSeriesBouquets(self):
        if debugs:
            print("*** createSeriesBouquets ***")

        if not self.series_stream_data:
            self.finished()
            return

        if cfg.groups.value and not self.bouquet_tv:
            self.buildBouquetTvGroupedFile()

        bouquet_tv_string = ""

        if cfg.groups.value and not self.userbouquet:
            bouquet_tv_string += "#NAME " + str(self.playlist_info["name"]) + "\n"

        bouquet_filename = ""

        # Build dictionary for fast category lookups
        cat_map = {}
        for stream in self.series_stream_data:
            cat_id = str(stream["category_id"])
            if cat_id not in cat_map:
                cat_map[cat_id] = []
            cat_map[cat_id].append(stream)

        # Write top-level bouquet entries
        for category in self.series_categories:
            category_id = category.get("category_name", "")

            if not category_id:
                continue

            # Skip hidden or missing categories
            if str(category_id) in self.data["series_categories_hidden"] or str(category_id) not in cat_map:
                continue

            if cfg.groups.value:
                bouquet_filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_" + str(self.name) + ".tv"
                bouquet = "subbouquet"
                self.userbouquet = True
            else:
                bouquet_filename = "/etc/enigma2/bouquets.tv"
                bouquet = "userbouquet"

            bouquet_tv_string += '#SERVICE 1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "' + bouquet + ".bouquetmakerxtream_series_" + str(self.name) + "_" + bmx.safeName(category["category_name"]) + '.tv" ORDER BY bouquet\n'

        if bouquet_filename:
            with open(bouquet_filename, "a+") as f:
                f.write(str(bouquet_tv_string))

            category_batches = [self.series_categories[i:i + 10] for i in range(0, len(self.series_categories), 10)]

            for batch_num, category_batch in enumerate(category_batches):
                for category in category_batch:
                    category_id = category.get("category_name", "")

                    if not category_id:
                        continue

                    if str(category_id) in self.data["series_categories_hidden"] or str(category_id) not in cat_map:
                        continue

                    bouquet_title = self.name + "_" + bmx.safeName(category["category_name"])
                    self.total_count += 1
                    output_string = ""

                    if self.settings["prefix_name"] and not cfg.groups.value:
                        output_string += "#NAME " + self.name + " Series - " + category["category_name"] + "\n"
                    else:
                        output_string += "#NAME " + "Series - " + category["category_name"] + "\n"

                    for stream in cat_map[str(category_id)]:
                        output_string += stream["bouquet_string"]

                    if cfg.groups.value:
                        filename = "/etc/enigma2/subbouquet.bouquetmakerxtream_series_" + str(bouquet_title) + ".tv"
                    else:
                        filename = "/etc/enigma2/userbouquet.bouquetmakerxtream_series_" + str(bouquet_title) + ".tv"

                    with open(filename, "w+") as f:
                        f.write(output_string)

        self.clearCaches()
        self.finished()

    def buildBouquetTvGroupedFile(self):
        if debugs:
            print("*** buildBouquetTvGroupedFile ***")
        exists = False
        groupname = "userbouquet.bouquetmakerxtream_" + str(self.name) + ".tv"
        with open("/etc/enigma2/bouquets.tv", "r") as f:
            for ln, line in enumerate(f):
                if str(groupname) in line:
                    exists = True
                    break

        if not exists:
            with open("/etc/enigma2/bouquets.tv", "a+") as f:
                bouquet_tv_string = '#SERVICE 1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "' + str(groupname) + '" ORDER BY bouquet\n'
                f.write(str(bouquet_tv_string))

        # Ensure the top-level reference always has a valid target, including
        # builds where the provider returns no usable categories.
        grouped_path = join("/etc/enigma2", groupname)
        if not isfile(grouped_path):
            with open(grouped_path, "w") as f:
                f.write("#NAME " + str(self.playlist_info["name"]) + "\n")
            self.userbouquet = True

        self.bouquet_tv = True

    def buildXmltvSource(self):
        if debugs:
            print("*** buildXmltvSource ***")
        import xml.etree.ElementTree as ET

        file_path = "/etc/epgimport/"
        epg_filename = "bouquetmakerxtream." + str(self.name) + ".channels.xml"
        channel_path = join(file_path, epg_filename)
        source_file = "/etc/epgimport/bouquetmakerxtream.sources.xml"

        if not isfile(source_file) or stat(source_file).st_size == 0:
            with open(source_file, "w") as f:
                xml_str = '<?xml version="1.0" encoding="utf-8"?>\n'
                xml_str += "<sources>\n"
                xml_str += '<sourcecat sourcecatname="BouquetMakerXtream EPG">\n'
                xml_str += "</sourcecat>\n"
                xml_str += "</sources>\n"
                f.write(xml_str)

        try:
            tree = ET.parse(source_file, parser=ET.XMLParser(encoding="utf-8"))
            root = tree.getroot()
            sourcecat = root.find("sourcecat")

            for elem in root.iter():
                for child in list(elem):
                    description = ""
                    if child.tag == "source":
                        try:
                            description = child.find("description").text

                            if str(self.name) == str(description):
                                elem.remove(child)
                        except:
                            pass

            epg_offset = 0
            try:
                epg_offset = int(self.settings.get("epg_offset", 0))
            except:
                pass

            if epg_offset > 0:
                offset_str = "-{0:02d}00".format(epg_offset)
            elif epg_offset < 0:
                offset_str = "{0:02d}00".format(abs(epg_offset))
            else:
                offset_str = "0000"

            source = ET.SubElement(
                sourcecat,
                "source",
                type="gen_xmltv",
                nocheck="1",
                offset=offset_str,
                channels=channel_path
            )

            description = ET.SubElement(source, "description")
            description.text = str(self.name)

            url = ET.SubElement(source, "url")
            url.text = str(self.xmltv_api)

            tree.write(source_file)

        except Exception as e:
            print(e)

        try:
            with open(source_file, "r+") as f:
                xml_str = f.read()
                f.seek(0)
                doc = minidom.parseString(xml_str)
                xml_output = doc.toprettyxml(encoding="utf-8", indent="\t")
                try:
                    xml_output = linesep.join([s for s in xml_output.splitlines() if s.strip()])
                except:
                    xml_output = linesep.join([s for s in xml_output.decode().splitlines() if s.strip()])
                f.write(xml_output)
        except Exception as e:
            print(e)

        self.buildXmltvChannels()

    def buildXmltvChannels(self):
        if debugs:
            print("*** buildXmltvChannels ***")
        file_path = "/etc/epgimport/"
        epg_filename = "bouquetmakerxtream." + str(self.name) + ".channels.xml"
        channel_path = join(file_path, epg_filename)

        if not isfile(channel_path):
            open(channel_path, "a").close()

        with open(channel_path, "w") as f:
            xml_str = '<?xml version="1.0" encoding="utf-8"?>\n'
            xml_str += "<channels>\n"

            if self.live_stream_data:
                for stream in self.live_stream_data:
                    if stream["xml_str"] and stream["xml_str"] is not None:
                        xml_str += stream["xml_str"]
            xml_str += "</channels>\n"
            f.write(xml_str)

    def clearCaches(self):
        if debugs:
            print("*** clearCaches ***")
        try:
            system("echo 1 > /proc/sys/vm/drop_caches")
            system("echo 2 > /proc/sys/vm/drop_caches")
            system("echo 3 > /proc/sys/vm/drop_caches")
        except:
            pass
