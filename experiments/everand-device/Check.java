package org.placekeeper.everandcheck;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ResolveInfo;
import android.media.MediaMetadata;
import android.media.browse.MediaBrowser;
import android.media.session.MediaController;
import android.media.session.PlaybackState;
import android.os.Bundle;
import android.service.media.MediaBrowserService;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.List;

public final class Check extends Activity {
    private static final String TARGET = "com.scribd.app.reader0";
    private MediaBrowser browser;
    private TextView result;
    private Button check;
    private final Runnable timeout = () -> report("Connection timed out.");

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(48, 120, 48, 96);
        scroll.addView(layout);
        TextView intro = new TextView(this);
        intro.setTextSize(19);
        intro.setText("Everand audio check\n\nPause a test audiobook in Everand on this phone. Compare the result with the paused player.\n\nLocal session only. No playback changes, uploads or saved results.");
        layout.addView(intro);
        check = new Button(this);
        check.setText("Check paused session");
        check.setOnClickListener(v -> inspect());
        layout.addView(check);
        result = new TextView(this);
        result.setTextSize(18);
        layout.addView(result);
        setContentView(scroll);
    }

    private void inspect() {
        check.setEnabled(false);
        result.setText("Checking…");
        List<ResolveInfo> services = getPackageManager().queryIntentServices(
            new Intent(MediaBrowserService.SERVICE_INTERFACE).setPackage(TARGET), 0);
        if (services.size() != 1 || !services.get(0).serviceInfo.exported) {
            report("No unique public media browser. Check that Everand is installed and enabled.");
            return;
        }
        ComponentName component = new ComponentName(TARGET, services.get(0).serviceInfo.name);
        MediaBrowser.ConnectionCallback callback = new MediaBrowser.ConnectionCallback() {
            @Override public void onConnected() {
                if (browser == null || !browser.isConnected()) return;
                try {
                    MediaController player = new MediaController(Check.this, browser.getSessionToken());
                    if (!TARGET.equals(player.getPackageName())) {
                        report("Unexpected session owner. Check stopped.");
                        return;
                    }
                    report(snapshot(player.getMetadata(), player.getPlaybackState()));
                } catch (SecurityException | IllegalStateException e) {
                    report("No access to this session.");
                }
            }
            @Override public void onConnectionFailed() { report("Everand declined or could not provide a session."); }
            @Override public void onConnectionSuspended() { report("Everand disconnected."); }
        };
        browser = new MediaBrowser(this, component, callback, null);
        check.postDelayed(timeout, 8000);
        try {
            browser.connect();
        } catch (SecurityException | IllegalStateException e) {
            report("Media browser unavailable to this app.");
        }
    }

    private static String snapshot(MediaMetadata m, PlaybackState s) {
        if (s == null || s.getState() != PlaybackState.STATE_PAUSED)
            return "No paused session. Pause playback in Everand and check again.";
        String title = m == null ? null : m.getString(MediaMetadata.METADATA_KEY_TITLE);
        String album = m == null ? null : m.getString(MediaMetadata.METADATA_KEY_ALBUM);
        long duration = m == null ? 0 : m.getLong(MediaMetadata.METADATA_KEY_DURATION);
        long position = s.getPosition();
        boolean seek = (s.getActions() & PlaybackState.ACTION_SEEK_TO) != 0;
        return "Title: " + (title == null ? "unknown" : title)
            + "\nAlbum: " + (album == null ? "unknown" : album)
            + "\nPosition: " + (position < 0 ? "unknown" : position + " ms")
            + "\nDuration: " + (duration <= 0 ? "unknown" : duration + " ms")
            + "\nSeek advertised: " + (seek ? "yes" : "no")
            + "\n\nThis may be a stale chapter position. Cloud sync and seeking are untested.";
    }

    private void report(String message) {
        check.removeCallbacks(timeout);
        if (browser != null) {
            MediaBrowser current = browser;
            browser = null;
            current.disconnect();
        }
        result.setText(message);
        check.setEnabled(true);
    }

    @Override protected void onStop() {
        report("");
        super.onStop();
    }
}
