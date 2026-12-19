package se.middagsfynd.app;

import android.app.Activity;

import com.google.android.play.core.appupdate.AppUpdateInfo;
import com.google.android.play.core.appupdate.AppUpdateManager;
import com.google.android.play.core.appupdate.AppUpdateManagerFactory;
import com.google.android.play.core.appupdate.AppUpdateOptions;
import com.google.android.play.core.install.InstallStateUpdatedListener;
import com.google.android.play.core.install.model.AppUpdateType;
import com.google.android.play.core.install.model.InstallStatus;
import com.google.android.play.core.install.model.UpdateAvailability;

/**
 * "Det finns en uppdatering": frågar Google Play när appen öppnas och visar Plays egen ruta.
 * Uppdateringen laddas ner medan appen används och installeras när man lämnar appen,
 * så att den aldrig startar om mitt i något.
 */
final class UpdatePrompt {

    private static final int REQUEST = 4711;

    private final Activity activity;
    private final AppUpdateManager manager;
    private final InstallStateUpdatedListener onState = state -> {
        if (state.installStatus() == InstallStatus.DOWNLOADED) ready = true;
    };
    private boolean ready = false;

    UpdatePrompt(Activity activity) {
        this.activity = activity;
        manager = AppUpdateManagerFactory.create(activity);
        manager.registerListener(onState);
    }

    /** Anropas när appen öppnas. */
    void check() {
        manager.getAppUpdateInfo().addOnSuccessListener(info -> {
            if (activity.isFinishing() || activity.isDestroyed()) return;
            if (info.installStatus() == InstallStatus.DOWNLOADED) manager.completeUpdate();
            else if (info.updateAvailability() == UpdateAvailability.UPDATE_AVAILABLE
                    && info.isUpdateTypeAllowed(AppUpdateType.FLEXIBLE)) ask(info);
        });
    }

    private void ask(AppUpdateInfo info) {
        try {
            manager.startUpdateFlowForResult(info, activity,
                    AppUpdateOptions.newBuilder(AppUpdateType.FLEXIBLE).build(), REQUEST);
        } catch (Exception ignored) {
            // Ingen Play Butik, eller så gick rutan inte att visa: fortsätt utan.
        }
    }

    /** Anropas när appen hamnar i bakgrunden: installerar en färdig nedladdning. */
    void finishIfReady() {
        if (ready) manager.completeUpdate();
    }

    void close() { manager.unregisterListener(onState); }
}
