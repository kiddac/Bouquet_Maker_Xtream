#!/usr/bin/python
# -*- coding: utf-8 -*-

from os.path import join

from enigma import eTimer

from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.ProgressBar import ProgressBar
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen

from . import _, bouquet_globals as glob, bouquetorder, globalfunctions as bmx
from .buildbouquets import BmxBuildBouquets
from .playliststorage import load_playlist_stores, write_playlist_json
from .plugin import cfg, debugs, dir_etc, epgimporter, screenwidth, skin_directory

try:
	from urllib.parse import quote
except ImportError:
	from urllib import quote


def _safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class PlaylistUpdateMixin:
	"""Run the bouquet builder for all providers, keeping their stores separate."""

	def loadPlaylistStores(self):
		self.playlist_stores = load_playlist_stores(dir_etc, cfg.playlists_json.value)
		self.playlists_all = []
		self.playlist_sources = {}
		self.bouquets = []
		self.updatedCount = 0
		for path, playlists in self.playlist_stores:
			self.playlists_all.extend(playlists)
			for playlist in playlists:
				info = playlist["playlist_info"]
				settings = playlist.get("settings") or {}
				if info.get("bouquet") is not True or info.get("playlist_type") not in ("xtream", "external", "local"):
					continue
				# Without a selected section there is no next job to finish the update.
				if not any(settings.get(x) for x in ("show_live", "show_vod", "show_series")):
					continue
				self.bouquets.append(playlist)
				# Different files may contain the same provider URL.
				self.playlist_sources[id(playlist)] = (path, playlists)
		self.bouquets_len = len(self.bouquets)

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
		except (OSError, IOError, ValueError) as error:
			print("[BouquetMakerXtream] Unable to save playlist store:", error)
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

	def downloadExternal(self):
		self.updateM3u(bmx.downloadM3U8File(self.external_url))

	def parseLocal(self):
		# The parser reads local files from the configured playlist directory.
		self.updateM3u(None)

	def updateM3u(self, response):
		if self.playlist_info["playlist_type"] == "local" or response:
			try:
				self.parseFullM3u8Data(response)
			except (OSError, IOError, ValueError) as error:
				print("[BouquetMakerXtream] Unable to read playlist:", error)
			else:
				if self.live_streams or self.vod_streams or self.series_streams:
					self.deleteExistingRefs()
					self.nextJob(_("Processing live data..."), self.loadLive)
					return
		self.nextPlaylist()


class BmxUpdate(PlaylistUpdateMixin, BmxBuildBouquets):
    def __init__(self, session, runtype):
        # Only the single-provider builder uses its own setup screen.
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

    def start(self):
        if self.runtype == "manual":
            self["progress"].setRange((0, self.progress_range))
            self["progress"].setValue(self.progress_value)

        self["status"].setText(_("Updating Playlist %d of %d") % (self.bouq + 1, self.bouquets_len))
        if self.playlist_info["playlist_type"] == "xtream":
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
