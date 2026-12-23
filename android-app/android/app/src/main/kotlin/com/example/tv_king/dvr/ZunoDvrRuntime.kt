package com.example.tv_king.dvr

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.app.UiModeManager
import android.content.res.Configuration
import android.util.Log
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import com.example.tv_king.R
import com.example.tv_king.gallery.GalleryExporter
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.embedding.engine.dart.DartExecutor
import io.flutter.plugin.common.MethodChannel
import java.lang.ref.WeakReference

private const val WAKE = "zuno.dvr.WAKE"
private const val KEEP = "zuno.dvr.KEEP"
private const val STOP = "zuno.dvr.STOP"
private const val NEXT = "nextMs"
private const val UNTIL = "untilMs"
private const val WINDOWS = "windows"
private const val RETRY = "retryMs"
private const val RETRY_DELAY = 30_000L
private const val NOTICE = 0x445652
private const val CATEGORY = "zuno.dvr"
private const val PERMISSIONS = 55031
private const val EXPORT_LIMIT = 25 * 60_000L
private const val START_GRACE = 45_000L
private const val FINISH_GRACE = 30_000L
private const val LEASE = 120_000L
private const val FLAGS = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT

internal enum class DvrPhase(val label: Int) {
    STARTING(R.string.zuno_dvr_start),
    RECORDING(R.string.zuno_dvr_recording),
}

// Il suffit d'une paire d'horaires, même lorsque plusieurs chaînes
// partagent une échéance. Seul Dart sait quelles captures sont autorisées.
internal data class DvrWindow(val start: Long, val end: Long) {
    fun active(now: Long) = start <= now && now < end

    companion object {
        fun read(row: List<*>): DvrWindow? {
            if (row.size != 2) return null
            val start = row[0]?.toString()?.toLongOrNull() ?: return null
            val end = row[1]?.toString()?.toLongOrNull() ?: return null
            return if (start > 0L && end > start) DvrWindow(start, end) else null
        }
    }
}

/**
 * Un seul moteur, créé sur le fil principal, que le premier arrivant soit
 * l’activité ou l’alarme. Il ne faut jamais ouvrir deux planificateurs Dart
 * sur le même fichier de préférences, même pendant le retour à l’écran.
 *
 * Le service ne connaît aucune adresse de flux, clé ou donnée de profil.
 * Le moteur Dart garde la responsabilité de tout contrôle d’accès.
 */
object ZunoDvrRuntime {
    private val ui = Handler(Looper.getMainLooper())
    private var host = WeakReference<Activity>(null)
    private var shared: FlutterEngine? = null
    private var bridge: MethodChannel? = null
    private var gallery: GalleryExporter? = null
    private val permissions = mutableListOf<MethodChannel.Result>()
    private val permissionTimeout = Runnable { host.get()?.let { finishPermissions(it) } }
    private val publications = mutableMapOf<Runnable, Long>()
    internal var phase = DvrPhase.STARTING
        private set
    private var service: ZunoDvrService? = null
    private var until = 0L
    private var starting = false
    private var stopping = false
    private var revision = 0L
    private val replies = mutableListOf<(Boolean) -> Unit>()

    private val release = Runnable {
        // Détruire le moteur après les écritures de fin de capture et la
        // fermeture des vues. Une reprise ou une rotation annule ce délai.
        if (host.get() == null && service == null && !starting && publications.isEmpty()) {
            gallery?.detach()
            gallery = null
            bridge?.setMethodCallHandler(null)
            bridge = null
            val old = shared
            shared = null
            old?.destroy()
        }
    }

    fun engine(context: Context): FlutterEngine {
        check(Looper.myLooper() == Looper.getMainLooper())
        ui.removeCallbacks(release)
        shared?.let { return it }
        val app = context.applicationContext
        // Le constructeur enregistre les plugins. L’activité utilise
        // provideFlutterEngine et ne les enregistre donc pas une seconde fois.
        val engine = FlutterEngine(app)
        try {
            val messenger = engine.dartExecutor.binaryMessenger
            ZunoDvrStorage.register(app, messenger)
            // Avant le premier appel Dart, même en cas d'alarme à froid.
            gallery = GalleryExporter(messenger, app, beginPublication = ::beginPublication)
            bridge = MethodChannel(messenger, "zuno/dvr").also {
                it.setMethodCallHandler { call, result ->
                    when (call.method) {
                        "sync" -> sync(
                            app,
                            call.argument<Number>(NEXT)?.toLong(),
                            call.argument<Number>(UNTIL)?.toLong(),
                            call.argument<String>("phase"),
                            call.argument<List<*>>(WINDOWS)?.mapNotNull { row ->
                                (row as? List<*>)?.let { DvrWindow.read(it) }
                            },
                            result,
                        )
                        "permissions" -> askPermissions(app, result)
                        "visibility" -> result.success(permissionState(app)["notifications"])
                        "storage" -> askPermissions(app, result, false)
                        "attached" -> result.success(host.get() != null)
                        "settings" -> result.success(askForExactAlarm())
                        else -> result.notImplemented()
                    }
                }
            }
            shared = engine
            engine.dartExecutor.executeDartEntrypoint(DartExecutor.DartEntrypoint.createDefault())
            return engine
        } catch (failure: Exception) {
            gallery?.detach()
            gallery = null
            shared = null
            bridge?.setMethodCallHandler(null)
            bridge = null
            engine.destroy()
            throw failure
        }
    }

    fun attach(activity: Activity) {
        ui.removeCallbacks(release)
        if (host.get() !== activity) finishPermissions(activity.applicationContext)
        host = WeakReference(activity)
        // Canal déjà initialisé lors d’une reprise. À froid, main() charge
        // directement le planning avant le premier rendu.
        if (service != null) signal("tick")
    }

    fun detach(activity: Activity) {
        if (host.get() !== activity) return
        finishPermissions(activity.applicationContext)
        host.clear()
        releaseIfIdle()
    }

    private fun releaseIfIdle() {
        ui.removeCallbacks(release)
        if (host.get() == null && service == null && !starting && publications.isEmpty()) {
            ui.postDelayed(release, FINISH_GRACE)
        }
    }

    private fun signal(method: String) {
        bridge?.invokeMethod(method, null)
    }

    // Les dialogues ne sont autorisés qu'après une action de l'utilisateur.
    // Un refus des notifications n'interdit pas la capture privée. Android
    // 10+ n'exige aucune permission de lecture des vidéos de l'utilisateur.
    private fun granted(app: Context, name: String) = Build.VERSION.SDK_INT < 23 ||
        app.checkSelfPermission(name) == PackageManager.PERMISSION_GRANTED

    private fun galleryAllowed(app: Context) = Build.VERSION.SDK_INT !in 23..28 ||
        (granted(app, Manifest.permission.WRITE_EXTERNAL_STORAGE) && granted(app, Manifest.permission.READ_EXTERNAL_STORAGE))

    internal fun permissionState(app: Context): Map<String, Boolean> {
        val visible = runCatching {
            val manager = app.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            (Build.VERSION.SDK_INT < 33 || granted(app, Manifest.permission.POST_NOTIFICATIONS)) &&
                (Build.VERSION.SDK_INT < 24 || manager.areNotificationsEnabled()) &&
                (Build.VERSION.SDK_INT < 26 ||
                    manager.getNotificationChannel(CATEGORY)?.importance != NotificationManager.IMPORTANCE_NONE)
        }.getOrDefault(false)
        return mapOf("gallery" to galleryAllowed(app), "notifications" to visible)
    }

    internal fun requestingPermission(activity: Activity): Boolean =
        host.get() === activity && permissions.isNotEmpty()

    private var waitingForFocus = false

    internal fun focused(activity: Activity) {
        if (waitingForFocus && requestingPermission(activity)) finishPermissions(activity)
    }

    private fun finishPermissions(app: Context) {
        waitingForFocus = false
        if (permissions.isEmpty()) return
        ui.removeCallbacks(permissionTimeout)
        val results = permissions.toList()
        permissions.clear()
        val state = permissionState(app)
        results.forEach { it.success(state) }
    }

    private fun askPermissions(app: Context, result: MethodChannel.Result, notify: Boolean = true) {
        permissions.add(result)
        if (permissions.size > 1) return
        val activity = host.get()
        val missing = when {
            !galleryAllowed(app) -> arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE, Manifest.permission.READ_EXTERNAL_STORAGE)
            notify && Build.VERSION.SDK_INT >= 33 && !granted(app, Manifest.permission.POST_NOTIFICATIONS) ->
                arrayOf(Manifest.permission.POST_NOTIFICATIONS)
            else -> emptyArray()
        }
        if (missing.isEmpty() || activity == null || activity.isFinishing || activity.isDestroyed ||
            !activity.hasWindowFocus()) {
            finishPermissions(app)
            return
        }
        try {
            ui.postDelayed(permissionTimeout, 45_000L)
            activity.requestPermissions(missing, PERMISSIONS)
        } catch (_: RuntimeException) {
            finishPermissions(app)
        }
    }

    fun onPermissions(activity: Activity, code: Int, grants: IntArray) {
        if (code != PERMISSIONS || activity !== host.get() || permissions.isEmpty()) return
        if (Build.VERSION.SDK_INT in 23..28 && grants.isNotEmpty()) {
            gallery?.legacyDenied = !galleryAllowed(activity)
        }
        // Android peut répondre avant que la fenêtre recouvre le focus.
        // Attendre son retour avant toute tentative de REC au premier plan.
        if (!activity.hasWindowFocus() && !activity.isFinishing && !activity.isDestroyed) {
            waitingForFocus = true
            ui.removeCallbacks(permissionTimeout)
            ui.postDelayed(permissionTimeout, 2_500L)
            return
        }
        finishPermissions(activity.applicationContext)
    }

    // La copie locale peut attendre. Seul le moteur qui attend la réponse
    // du worker est retenu brièvement, sans FGS ni verrou de réveil DVR.
    private fun beginPublication(): Runnable {
        val releaseExport = object : Runnable {
            override fun run() {
                if (publications.remove(this) == null) return
                ui.removeCallbacks(this)
                releaseIfIdle()
            }
        }
        ui.removeCallbacks(release)
        publications[releaseExport] = System.currentTimeMillis() + EXPORT_LIMIT
        ui.postDelayed(releaseExport, EXPORT_LIMIT)
        return releaseExport
    }

    private fun protect(owner: ZunoDvrService) {
        if (stopping || until <= System.currentTimeMillis()) { owner.finish(); return }
        owner.update(phase)
        if (service === owner) owner.protect(until)
    }

    private fun askForExactAlarm(): Boolean {
        val activity = host.get() ?: return false
        if (Build.VERSION.SDK_INT < 31) return true
        if (activity.isFinishing || activity.isDestroyed) return false
        return runCatching {
            val intent = Intent(
                Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                Uri.parse("package:${activity.packageName}"),
            )
            activity.startActivity(intent)
            true
        }.getOrDefault(false)
    }

    private fun sync(
        app: Context, next: Long?, end: Long?, state: String?,
        windows: List<DvrWindow>?, reply: MethodChannel.Result,
    ) {
        val current = ++revision
        until = end?.takeIf { it > System.currentTimeMillis() } ?: 0L
        phase = when (state) {
            "starting" -> DvrPhase.STARTING
            else -> DvrPhase.RECORDING
        }
        val live = service
        // Une minuterie Dart de l’activité masquée peut précéder de peu
        // l’alarme Android. Ne pas supprimer l’alarme avant d’avoir le
        // service, elle peut être la seule autorisation de le démarrer.
        val due = until > 0L && live == null &&
            (starting || ZunoDvrAlarm.waiting(app))
        val exact = due || ZunoDvrAlarm.schedule(app, next, windows)
        val answer = { ready: Boolean ->
            // Une réponse tardive ne doit pas ressusciter une annulation.
            val armed = if (due && ready && current == revision) {
                ZunoDvrAlarm.schedule(app, next, windows)
            } else exact
            reply.success(mapOf("exact" to armed, "foreground" to ready))
        }
        if (until == 0L) {
            stopping = false
            live?.let { protect(it) }
            answer(false)
        } else if (stopping || permissionState(app)["notifications"] != true) {
            if (live != null) expired(live)
            answer(false)
        } else if (live != null) {
            protect(live)
            answer(service === live)
        } else if (host.get()?.let { !it.isFinishing && !it.isDestroyed && it.hasWindowFocus() } != true) {
            // Le minuteur Dart n'autorise pas de démarrage en arrière-plan.
            // Seul le receiver de l'alarme exacte peut le demander à l'heure prévue.
            if (due) {
                replies.add(answer)
                ui.postDelayed({ if (replies.remove(answer)) answer(false) }, 2_500L)
            } else answer(false)
        } else {
            // Le retour de startForegroundService ne confirme pas que la
            // notification a bien été publiée. Attendre onStartCommand.
            replies.add(answer)
            if (!starting) launch(app, KEEP)
        }
    }

    private val startTimeout = Runnable {
        if (starting) report(false)
    }

    private fun report(ready: Boolean) {
        ui.removeCallbacks(startTimeout)
        starting = false
        val pending = replies.toList()
        replies.clear()
        pending.forEach { it(ready) }
        releaseIfIdle()
    }

    private fun launch(app: Context, action: String, windowStart: Long? = null) {
        starting = true
        ui.removeCallbacks(startTimeout)
        ui.postDelayed(startTimeout, 2_500L)
        val request = Intent(app, ZunoDvrService::class.java).setAction(action)
        if (windowStart != null) request.putExtra(NEXT, windowStart)
        try {
            val component = if (Build.VERSION.SDK_INT >= 26) {
                app.startForegroundService(request)
            } else {
                app.startService(request)
            }
            if (component == null) report(false)
        } catch (_: RuntimeException) {
            // Autorisation refusée, processus en arrière-plan ou quota épuisé.
            // La lecture en cours peut continuer au premier plan dans l’app.
            report(false)
        }
    }

    internal fun alarm(app: Context, windowStart: Long?) {
        if (windowStart == null || !ZunoDvrAlarm.pending(app, windowStart) || stopping ||
            permissionState(app)["notifications"] != true) return
        if (service == null) {
            launch(app, WAKE, windowStart)
        } else {
            signal("tick")
        }
    }

    internal fun ready(owner: ZunoDvrService, alarm: Boolean) {
        service = owner
        if (alarm) {
            // Le premier tick relit l’heure, l’accès et la source depuis la
            // box. En l’absence de réponse, ne jamais conserver le verrou.
            until = maxOf(until, System.currentTimeMillis() + START_GRACE)
            phase = DvrPhase.STARTING
            protect(owner)
            engine(owner)
            signal("tick")
        } else if (until > System.currentTimeMillis()) {
            protect(owner)
        } else {
            owner.finish()
        }
        report(service === owner)
    }

    internal fun refused(owner: ZunoDvrService) {
        if (service === owner) service = null
        report(false)
    }

    internal fun closed(owner: ZunoDvrService) {
        if (service !== owner) return
        service = null
        until = 0L
        releaseIfIdle()
    }

    internal fun expired(owner: ZunoDvrService) {
        if (service !== owner) return
        stopping = true
        try { signal("stopAll") } finally { owner.finish() }
    }

    internal fun stopRequested() {
        val owner = service ?: return
        stopping = true
        // Une seule demande, même si plusieurs appuis arrivent pendant la fermeture.
        owner.protect(System.currentTimeMillis())
        signal("stopAll")
    }
}

/**
 * L'alarme ne transporte qu'une échéance. Dans les préférences privées
 * chaque paire début/fin permet de retrouver la suivante après un redémarrage
 * sans lancer le moteur Flutter pour une émission déjà terminée.
 */
class ZunoDvrAlarm : BroadcastReceiver() {
    companion object {
        private fun windows(context: Context): List<DvrWindow>? =
            context.getSharedPreferences(CATEGORY, Context.MODE_PRIVATE)
                .getStringSet(WINDOWS, null)?.mapNotNull { DvrWindow.read(it.split(':')) }

        internal fun pending(context: Context, start: Long): Boolean {
            val now = System.currentTimeMillis()
            return windows(context)?.any { it.start == start && it.active(now) } == true
        }

        internal fun waiting(context: Context): Boolean {
            val prefs = context.getSharedPreferences(CATEGORY, Context.MODE_PRIVATE)
            val previous = prefs.getLong(NEXT, 0L)
            val now = System.currentTimeMillis()
            if (previous <= 0L || previous > now) return false
            val active = windows(context)?.any { it.active(now) } ?: (now - previous <= 60_000L)
            if (!active) return false
            // Avant Android 12 les alarmes exactes ne requièrent pas d'accès
            // spécial. Le minuteur Dart peut tout de même les précéder.
            if (Build.VERSION.SDK_INT < 31) return true
            val alarm = context.getSystemService(Context.ALARM_SERVICE) as? AlarmManager
            return runCatching { alarm?.canScheduleExactAlarms() == true }.getOrDefault(false)
        }

        @SuppressLint("ScheduleExactAlarm")
        internal fun schedule(
            context: Context,
            requested: Long?,
            windows: List<DvrWindow>? = null,
            delivered: Boolean = false,
        ): Boolean {
            val prefs = context.getSharedPreferences(CATEGORY, Context.MODE_PRIVATE)
            val manager = context.getSystemService(Context.ALARM_SERVICE) as? AlarmManager
                ?: return false
            val now = System.currentTimeMillis()
            val valid = windows?.filter { it.end > now }
            val future = if (valid == null) {
                // Ancien client sans date de fin. Ne jamais inventer un
                // créneau de rattrapage dont on ne connaît pas la durée.
                requested?.takeIf { it > now }
            } else valid.filter { it.start > now }.minOfOrNull { it.start }
            val end = valid?.filter { it.active(now) }?.maxOfOrNull { it.end }
            // Une permission rétablie ou un redémarrage peut survenir en
            // cours d'émission. Réarmer une alarme, sans lancer de service
            // depuis BOOT_COMPLETED. Après livraison, ne prévoir qu'un seul
            // secours et toujours donner priorité au prochain programme.
            val rescue = end?.let { deadline ->
                when {
                    !delivered -> now + 1_000L
                    prefs.getLong(RETRY, 0L) == requested -> null
                    else -> now + minOf(RETRY_DELAY, (deadline - now) / 2)
                }?.takeIf { it > now && it < deadline && (future == null || it < future) }
            }
            val next = rescue ?: future ?: 0L
            val retry = if (delivered && rescue != null) rescue else 0L
            val trigger = Intent(context, ZunoDvrAlarm::class.java)
                .setAction(WAKE).putExtra(NEXT, next)
            val alarm = PendingIntent.getBroadcast(context, NOTICE, trigger, FLAGS)
            return try {
                // Conserver aussi les heures des autres émissions en cas de
                // refus des alarmes ou de démarrage du service impossible.
                val saved = valid?.map { "${it.start}:${it.end}" }?.toSet()
                if (prefs.getLong(NEXT, 0L) != next || prefs.getLong(RETRY, 0L) != retry ||
                    prefs.getStringSet(WINDOWS, null) != saved) {
                    prefs.edit().putLong(NEXT, next).putLong(RETRY, retry)
                        .putStringSet(WINDOWS, saved).apply()
                }
                val exact = Build.VERSION.SDK_INT < 31 || manager.canScheduleExactAlarms()
                if (next == 0L || !exact) {
                    manager.cancel(alarm)
                } else if (Build.VERSION.SDK_INT >= 23) {
                    manager.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, next, alarm)
                } else {
                    manager.setExact(AlarmManager.RTC_WAKEUP, next, alarm)
                }
                exact
            } catch (_: RuntimeException) {
                // Une permission peut avoir été révoquée entre les deux appels.
                false
            }
        }
    }

    override fun onReceive(context: Context, intent: Intent) {
        val prefs = context.getSharedPreferences(CATEGORY, Context.MODE_PRIVATE)
        val next = prefs.getLong(NEXT, 0L)
        when (intent.action) {
            STOP -> ZunoDvrRuntime.stopRequested()
            WAKE -> {
                if (next <= 0L || intent.getLongExtra(NEXT, -1L) != next) return
                val slots = windows(context)
                val now = System.currentTimeMillis()
                if (next > now) {
                    schedule(context, next, slots)
                    return
                }
                // Armer le secours AVANT la tentative, même si Android tue
                // le processus entre le réveil et onStartCommand. La prise
                // en charge depuis Dart remplace aussitôt cette échéance.
                val slot = slots?.filter { it.active(now) }?.maxByOrNull { it.end }
                schedule(context, next, slots, delivered = true)
                if (slots == null || slot != null) {
                    ZunoDvrRuntime.alarm(context.applicationContext, slot?.start)
                }
            }
            Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED,
            AlarmManager.ACTION_SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED -> {
                val slots = windows(context)
                if (next > 0L || !slots.isNullOrEmpty()) schedule(context, next, slots)
            }
        }
    }
}

/** Service de transfert, sans lecteur ni seconde connexion aux chaînes. */
class ZunoDvrService : Service() {
    private val timer = Handler(Looper.getMainLooper())
    private var lock: PowerManager.WakeLock? = null
    private var end = 0L
    private var displayed: DvrPhase? = null
    private var activeType = 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val action = intent?.action
        if (action != KEEP && action != WAKE) {
            finish()
            return START_NOT_STICKY
        }
        // L'intention peut être livrée après annulation, prise en charge
        // par Dart ou fin du créneau. Respecter un autre service déjà actif.
        val start = intent.getLongExtra(NEXT, 0L)
        if (ZunoDvrRuntime.permissionState(this)["notifications"] != true ||
            (action == WAKE && (start <= 0L || !ZunoDvrAlarm.pending(this, start)))) {
            if (displayed == null) {
                ZunoDvrRuntime.refused(this)
                finish()
            }
            return START_NOT_STICKY
        }
        try {
            update(if (action == WAKE) DvrPhase.STARTING else ZunoDvrRuntime.phase)
            if (displayed == null) return START_NOT_STICKY
            ZunoDvrRuntime.ready(this, action == WAKE)
        } catch (_: RuntimeException) {
            ZunoDvrRuntime.refused(this)
            finish()
        }
        return START_NOT_STICKY
    }

    // Android classe le DVR de la TV dans mediaPlayback. Sur téléphone
    // et tablette, le relais télécharge le flux réseau pendant le créneau.
    // Les deux types du manifeste ne sont jamais activés ensemble.
    internal fun update(phase: DvrPhase) {
        val tv = packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK) ||
            (getSystemService(Context.UI_MODE_SERVICE) as? UiModeManager)?.currentModeType ==
                Configuration.UI_MODE_TYPE_TELEVISION
        val type = if (tv) ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
                   else ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
        if (displayed == phase && activeType == type) return
        try {
            val notification = notice(phase)
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTICE, notification, type)
            else startForeground(NOTICE, notification)
            displayed = phase
            activeType = type
            Log.i("ZunoDvr", "foreground phase=$phase type=$type")
        } catch (_: RuntimeException) {
            displayed = null
            ZunoDvrRuntime.refused(this)
            finish()
        }
    }

    @Suppress("DEPRECATION")
    private fun notice(phase: DvrPhase): Notification {
        val title = applicationInfo.loadLabel(packageManager)
        val builder = if (Build.VERSION.SDK_INT >= 26) {
            val notifications = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            notifications.createNotificationChannel(
                NotificationChannel(CATEGORY, "DVR", NotificationManager.IMPORTANCE_LOW),
            )
            Notification.Builder(this, CATEGORY)
        } else {
            Notification.Builder(this)
        }
        val stop = PendingIntent.getBroadcast(
            this, NOTICE + 1, Intent(this, ZunoDvrAlarm::class.java).setAction(STOP), FLAGS,
        )
        val launch = packageManager.getLeanbackLaunchIntentForPackage(packageName)
            ?: packageManager.getLaunchIntentForPackage(packageName)
        if (launch != null) {
            launch.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            builder.setContentIntent(PendingIntent.getActivity(this, NOTICE, launch, FLAGS))
        }
        builder.addAction(android.R.drawable.ic_menu_close_clear_cancel, getString(R.string.zuno_dvr_stop), stop)
        if (Build.VERSION.SDK_INT >= 31) {
            builder.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        }
        return builder.setSmallIcon(android.R.drawable.ic_menu_save)
            .setContentTitle(title)
            .setContentText(getString(phase.label))
            .setUsesChronometer(phase == DvrPhase.RECORDING)
            .setShowWhen(true)
            .setOnlyAlertOnce(true)
            .setOngoing(true)
            .setCategory(Notification.CATEGORY_SERVICE)
            .build()
    }

    internal fun protect(until: Long) {
        end = until
        timer.removeCallbacks(checkDeadline)
        checkDeadline.run()
    }

    private val checkDeadline = object : Runnable {
        override fun run() {
            val remaining = end - System.currentTimeMillis() + FINISH_GRACE
            if (ZunoDvrRuntime.permissionState(this@ZunoDvrService)["notifications"] != true) {
                ZunoDvrRuntime.expired(this@ZunoDvrService)
                return
            }
            if (remaining <= 0L) {
                ZunoDvrRuntime.expired(this@ZunoDvrService)
                return
            }
            // Un verrou abandonné expire même si le fil principal se bloque.
            val duration = minOf(remaining, LEASE)
            runCatching {
                val power = getSystemService(Context.POWER_SERVICE) as PowerManager
                val held = lock ?: power.newWakeLock(
                    PowerManager.PARTIAL_WAKE_LOCK, "ZUNO:DVR",
                ).apply { setReferenceCounted(false) }.also { lock = it }
                held.acquire(duration)
            }
            timer.postDelayed(this, minOf(remaining, LEASE / 2))
        }
    }

    private fun release() {
        timer.removeCallbacks(checkDeadline)
        if (displayed != null) Log.i("ZunoDvr", "foreground stopped type=$activeType")
        displayed = null
        val held = lock
        lock = null
        if (held?.isHeld == true) runCatching { held.release() }
        ZunoDvrRuntime.closed(this)
    }

    @Suppress("DEPRECATION")
    internal fun finish() {
        release()
        if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_REMOVE)
        else stopForeground(true)
        stopSelf()
    }

    // Sur Android 15, le quota dataSync est partagé entre services. L’arrêt
    // du service n’attend jamais la finalisation des fichiers par Dart.
    override fun onTimeout(startId: Int, fgsType: Int) {
        Log.i("ZunoDvr", "timeout type=$fgsType")
        ZunoDvrRuntime.expired(this)
        if (displayed != null) finish()
    }

    override fun onDestroy() {
        release()
        super.onDestroy()
    }
}
