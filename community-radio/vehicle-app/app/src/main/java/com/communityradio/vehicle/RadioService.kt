package com.communityradio.vehicle

import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.session.LibraryResult
import androidx.media3.session.MediaLibraryService
import androidx.media3.session.MediaSession
import androidx.media3.session.SessionError
import com.google.common.collect.ImmutableList
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture

/** UNBUILT scaffold. The only media is a generated tone, NOT a narrated story. */
class RadioService : MediaLibraryService() {
    private lateinit var player: ExoPlayer
    private var librarySession: MediaLibrarySession? = null
    private fun root() = MediaItem.Builder().setMediaId("root").setMediaMetadata(
        MediaMetadata.Builder().setTitle("연결 확인 전용 · 사연 미연결")
            .setIsBrowsable(true).setIsPlayable(false).setMediaType(MediaMetadata.MEDIA_TYPE_FOLDER_RADIO_STATIONS).build()
    ).build()
    private fun tone() = MediaItem.Builder().setMediaId("local-tone")
        .setUri("android.resource://$packageName/${R.raw.connection_tone}")
        .setMediaMetadata(MediaMetadata.Builder().setTitle("연결 확인용 신호음 · 음성 아님")
            .setIsBrowsable(false).setIsPlayable(true).setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC).build()).build()
    override fun onCreate() {
        super.onCreate()
        player = ExoPlayer.Builder(this).build().apply {
            setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_SPEECH).build(), true)
            setHandleAudioBecomingNoisy(true)
        }
        librarySession = MediaLibrarySession.Builder(this, player, object : MediaLibrarySession.Callback {
            override fun onConnect(session: MediaSession, controller: MediaSession.ControllerInfo): MediaSession.ConnectionResult {
                if (!controller.isTrusted && controller.packageName != packageName) return MediaSession.ConnectionResult.reject()
                return super.onConnect(session, controller)
            }
            override fun onGetLibraryRoot(session: MediaLibrarySession, browser: MediaSession.ControllerInfo, params: LibraryParams?): ListenableFuture<LibraryResult<MediaItem>> =
                Futures.immediateFuture(LibraryResult.ofItem(root(), params))
            override fun onGetChildren(session: MediaLibrarySession, browser: MediaSession.ControllerInfo, parentId: String, page: Int, pageSize: Int, params: LibraryParams?): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> {
                if (parentId != "root" || page < 0 || pageSize < 1) return Futures.immediateFuture(LibraryResult.ofError(SessionError.ERROR_BAD_VALUE))
                return Futures.immediateFuture(LibraryResult.ofItemList(if (page == 0) listOf(tone()) else emptyList(), params))
            }
            override fun onGetItem(session: MediaLibrarySession, browser: MediaSession.ControllerInfo, mediaId: String): ListenableFuture<LibraryResult<MediaItem>> =
                Futures.immediateFuture(if (mediaId == "local-tone") LibraryResult.ofItem(tone(), null) else LibraryResult.ofError(SessionError.ERROR_BAD_VALUE))
            override fun onAddMediaItems(session: MediaSession, controller: MediaSession.ControllerInfo, mediaItems: MutableList<MediaItem>): ListenableFuture<MutableList<MediaItem>> =
                Futures.immediateFuture(mediaItems.filter { it.mediaId == "local-tone" }.map { tone() }.toMutableList())
        }).build()
    }
    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo) = librarySession
    override fun onDestroy() {
        librarySession?.release(); player.release(); librarySession = null
        super.onDestroy()
    }
}
