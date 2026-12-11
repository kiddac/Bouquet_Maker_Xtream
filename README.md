# Bouquet_Maker_Xtream
Enigma2 IPTV Bouquet Creator

Create bouquets for Xtream Codes / XUI One, external m3u8 and local m3u8 playlists.

Categories and Channels can be hidden

Auto update option

## Active playlist files

Select **Main Settings → Active playlist file** to switch between text files in
the configured playlist folder. Each file retains its own saved settings and
hidden categories/channels in a separate JSON store. The default file keeps the
legacy `bmx_playlists.json` store; alternate files use `<filename-stem>-data.json`
in the BouquetMakerXtream configuration directory. Existing stores are not merged
or reset when switching files.

Manual and automatic bouquet updates include built bouquets from **all saved
playlist stores**, not just the active text file. Results are saved back only to
the owning store. The active selection is not changed by an update.
**Delete All BMX Bouquets** also clears the bouquet flags in every readable store.
**Delete Bouquets** lists built bouquets from all readable stores, including
inactive playlist files. Selected deletions clear their saved bouquet flags in
the owning stores without resetting playlist settings.

Keep provider/bouquet names unique across files: generated bouquet and EPG file
names still share one namespace. Previously overwritten settings cannot be
recovered without a backup.

Picons download option

Catch up option for xtream playlists via ChannelSelect screen if your provider has it. Catchup triggered via 


KEY_STOP

KEY_LIST

KEY_PVR

KEY_VIDEO

KEY_FILE

KEY_FAVORITES


Enjoy.

Beer/Coffee fund. 

https://paypal.me/kiddac

https://ko-fi.com/kiddac

