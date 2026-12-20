package se.middagsfynd.app;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Calendar;
import java.util.Locale;

/**
 * "Nya veckans meny är klar": en avisering på måndagen, bara om användaren har slagit på den.
 *
 * Telefonen vaknar på måndag runt klockan nio, läser sajtens vecka.json och visar aviseringen först
 * när den nya veckan verkligen är publicerad. Annars försöker den igen senare. Allt sköts av telefonen:
 * ingen server vet vem som har påminnelsen på.
 */
public class WeekReminder extends JobService {

    static final String EXTRA_OPEN = "nyvecka";
    private static final String PREFS = "paminnelse", CHANNEL = "nyvecka";
    private static final int JOB = 100, NOTE = 1, HOUR = 9;
    /** Måndag, tisdag eller onsdag: senare än så är det ingen nyhet längre. */
    private static final int LAST_DAY = 2;

    private volatile Thread worker;

    // ---- på, av och schema ----

    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences(PREFS, MODE_PRIVATE);
    }

    static boolean isOn(Context c) {
        return prefs(c).getBoolean("pa", false);
    }

    /** Får appen visa aviseringen? Kan vara avstängt för hela appen eller bara för kanalen. */
    static boolean allowed(Context c) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            return false;
        }
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (!nm.areNotificationsEnabled()) return false;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel ch = nm.getNotificationChannel(CHANNEL);
            return ch == null || ch.getImportance() != NotificationManager.IMPORTANCE_NONE;
        }
        return true;
    }

    static void set(Context c, boolean on) {
        prefs(c).edit().putBoolean("pa", on).apply();
        JobScheduler js = c.getSystemService(JobScheduler.class);
        js.cancel(JOB);
        js.cancel(JOB + 1);
        if (on) {
            makeChannel(c);
            schedule(c);
        }
    }

    /** Anropas när appen öppnas: den som redan är inne behöver ingen påminnelse samma dag. */
    static void opened(Context c) {
        prefs(c).edit().putLong("oppnad", System.currentTimeMillis()).apply();
        c.getSystemService(NotificationManager.class).cancel(NOTE);
        if (!isOn(c)) return;
        JobScheduler js = c.getSystemService(JobScheduler.class);
        if (js.getPendingJob(JOB) == null && js.getPendingJob(JOB + 1) == null) schedule(c);
    }

    /** Nästa måndag klockan nio. Varannan vecka har eget nummer, så att ett pågående jobb inte avbryts. */
    private static void schedule(Context c) {
        Calendar next = Calendar.getInstance();
        long now = next.getTimeInMillis();
        next.add(Calendar.DAY_OF_MONTH, -daysSinceMonday(next));
        next.set(Calendar.HOUR_OF_DAY, HOUR);
        next.set(Calendar.MINUTE, 0);
        next.set(Calendar.SECOND, 0);
        if (next.getTimeInMillis() <= now) next.add(Calendar.DAY_OF_MONTH, 7);
        int id = JOB + (int) (next.getTimeInMillis() / (7L * 24 * 3600 * 1000) % 2);
        c.getSystemService(JobScheduler.class).schedule(
                new JobInfo.Builder(id, new ComponentName(c, WeekReminder.class))
                        .setMinimumLatency(next.getTimeInMillis() - now)
                        .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                        .setBackoffCriteria(30 * 60 * 1000L, JobInfo.BACKOFF_POLICY_LINEAR)
                        .setPersisted(true)
                        .build());
    }

    private static int daysSinceMonday(Calendar d) {
        return (d.get(Calendar.DAY_OF_WEEK) + 5) % 7;
    }

    private static String day(Calendar d) {
        return String.format(Locale.ROOT, "%d-%02d-%02d",
                d.get(Calendar.YEAR), d.get(Calendar.MONTH) + 1, d.get(Calendar.DAY_OF_MONTH));
    }

    // ---- på måndagen ----

    @Override
    public boolean onStartJob(JobParameters params) {
        worker = new Thread(() -> {
            boolean again = false;
            try {
                again = run();
            } catch (Exception e) {
                again = true; // inget svar från sajten: försök igen senare
            }
            if (worker == null) return; // avbrutet av Android, som själv kör jobbet igen
            if (!again && isOn(this)) schedule(this);
            jobFinished(params, again);
        });
        worker.start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        worker = null;
        return isOn(this);
    }

    /** Svarar true om det är värt att försöka igen om en stund. */
    private boolean run() throws Exception {
        if (!isOn(this) || !allowed(this)) return false;
        Calendar today = Calendar.getInstance(), monday = (Calendar) today.clone(), opened = (Calendar) today.clone();
        int since = daysSinceMonday(today);
        monday.add(Calendar.DAY_OF_MONTH, -since);
        opened.setTimeInMillis(prefs(this).getLong("oppnad", 0));
        String week = day(monday);
        if (since > LAST_DAY || week.equals(prefs(this).getString("visad", ""))) return false;
        if (day(opened).compareTo(week) >= 0) return false; // har redan varit inne den här veckan
        if (!week.equals(publishedWeek())) return true;
        if (worker == null) return true;
        show();
        prefs(this).edit().putString("visad", week).apply();
        return false;
    }

    private static String publishedWeek() throws Exception {
        HttpURLConnection con = (HttpURLConnection) new URL(BuildConfig.SITE_URL + "vecka.json").openConnection();
        try {
            con.setConnectTimeout(15000);
            con.setReadTimeout(15000);
            con.setUseCaches(false);
            if (con.getResponseCode() != 200) return "";
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try (InputStream in = con.getInputStream()) {
                byte[] buf = new byte[1024];
                for (int n; (n = in.read(buf)) > 0 && out.size() < 10000; ) out.write(buf, 0, n);
            }
            return new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8)).optString("vecka");
        } finally {
            con.disconnect();
        }
    }

    // ---- aviseringen ----

    private static void makeChannel(Context c) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationChannel ch = new NotificationChannel(CHANNEL, c.getString(R.string.note_channel),
                NotificationManager.IMPORTANCE_DEFAULT);
        ch.setDescription(c.getString(R.string.note_channel_info));
        c.getSystemService(NotificationManager.class).createNotificationChannel(ch);
    }

    @SuppressWarnings("deprecation")
    private void show() {
        makeChannel(this);
        Intent open = new Intent(this, MainActivity.class).putExtra(EXTRA_OPEN, true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        Notification.Builder b = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, CHANNEL) : new Notification.Builder(this);
        getSystemService(NotificationManager.class).notify(NOTE, b
                .setSmallIcon(R.drawable.ic_note)
                .setColor(0xFF1C9B57)
                .setContentTitle(getString(R.string.note_title))
                .setContentText(getString(R.string.note_text))
                .setStyle(new Notification.BigTextStyle().bigText(getString(R.string.note_text)))
                .setContentIntent(PendingIntent.getActivity(this, 0, open,
                        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE))
                .setAutoCancel(true)
                .build());
    }
}
