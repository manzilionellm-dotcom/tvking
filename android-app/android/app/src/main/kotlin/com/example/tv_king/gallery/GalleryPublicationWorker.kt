package com.example.tv_king.gallery

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.annotation.Keep
import androidx.lifecycle.Observer
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequest
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

private const val CANCELLED = "CANCELLED"
private const val SAVED = "saved"
private const val DEFERRED = "NO_CHANNEL"
private const val MAX_DURATION_MS = 9 * 60_000L
private const val AWAIT_START_MS = 30_000L
private val visibilityLock = Any()

// Le nom de la tâche ne révèle ni le titre, ni le chemin de la capture.
private fun jobName(key: String) = "zuno-gallery-" + UUID.nameUUIDFromBytes(key.toByteArray())
private fun Context.publicationState() = getSharedPreferences("zuno_gallery_work", Context.MODE_PRIVATE)

/**
 * Un Worker ordinaire peut être recréé par Android sans Activity ni moteur Flutter.
 * WorkManager conserve les paramètres, pas les octets du film. Le journal de
 * GalleryStore retrouve la sortie après une interruption ou une réponse perdue.
 */
@Keep
class GalleryPublicationWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        val key = inputData.getString("recordingKey") ?: return failure("INVALID_ARGS")
        val name = jobName(key)
        val state = applicationContext.publicationState()
        val requestId = id.toString()
        val deadline = SystemClock.elapsedRealtime() + MAX_DURATION_MS
        val guard = object : PublicationGuard() {
            override fun check() {
                if (state.getString(name, null) == CANCELLED) throw ExportFailure(CANCELLED, "Annulé")
                if (isStopped || Thread.currentThread().isInterrupted) {
                    throw ExportFailure(DEFERRED, "Publication suspendue")
                }
                // Refuser une conversion trop longue en conservant la source. Aucun
                // basculement en service et aucune boucle de réessais automatiques.
                if (SystemClock.elapsedRealtime() >= deadline) {
                    throw ExportFailure("CONVERSION_FAILED", "Délai de conversion dépassé")
                }
            }

            override fun publish(makeVisible: () -> Unit) = synchronized(visibilityLock) {
                check()
                // Une requête remplacée après annulation ne peut plus valider sa copie.
                val token = state.getString(name, null)
                if (token != requestId && token != SAVED) throw ExportFailure(CANCELLED, "Annulé")
                makeVisible()
                state.edit().putString(name, SAVED).commit()
                Unit
            }
        }
        val outcome = GalleryConversion(applicationContext, guard).run(inputData.keyValueMap)
        return if (outcome.ok) Result.success()
        else failure(outcome.code ?: "EXPORT_FAILED", outcome.message)
    }

    private fun failure(code: String, message: String? = null): Result {
        val out = Data.Builder().putString("code", code)
        // Les messages de codec peuvent être très longs. Ne pas dépasser la limite de Data.
        if (message != null) out.putString("message", message.take(512))
        return Result.failure(out.build())
    }
}

/** Liaison asynchrone du canal Flutter avec la file persistante de l'application. */
internal class GalleryPublications(private val app: Context) {
    companion object {
        // Sérialise uniquement les demandes de planification et d'annulation.
        // Les conversions s'exécutent sur les threads WorkManager, jamais ici.
        private val commands = Executors.newSingleThreadExecutor()
    }

    private val ui = Handler(Looper.getMainLooper())
    private val watchers = mutableSetOf<Watch>()
    private var detached = false

    fun enqueue(args: Map<String, Any?>, complete: (ExportOutcome) -> Unit) {
        val key = args["recordingKey"] as? String
        val source = args["srcPath"] as? String
        val display = args["displayName"] as? String
        if (key.isNullOrBlank() || source.isNullOrBlank() || display.isNullOrBlank()) {
            complete(ExportOutcome.error("INVALID_ARGS", "Enregistrement incomplet"))
            return
        }
        commands.execute {
            try {
                val manager = WorkManager.getInstance(app)
                val name = jobName(key)
                val state = app.publicationState()
                val cancelled = state.getString(name, null) == CANCELLED
                if (cancelled && args["retryCancelled"] != true) {
                    ui.post { complete(ExportOutcome.error(CANCELLED, null)) }
                    return@execute
                }
                // Après un arrêt du processus au moment de l'annulation, retirer
                // l'ancienne requête avant d'autoriser une relance volontaire.
                if (cancelled) manager.cancelUniqueWork(name).result.get(10, TimeUnit.SECONDS)
                val existing = manager.getWorkInfosForUniqueWork(name).get(10, TimeUnit.SECONDS)
                    .firstOrNull { !it.state.isFinished }
                val id = existing?.id ?: run {
                    val input = Data.Builder().putString("recordingKey", key)
                        .putString("srcPath", source).putString("displayName", display)
                    for (field in listOf("expectedBytes", "recordedAtMillis")) {
                        (args[field] as? Number)?.let { input.putLong(field, it.toLong()) }
                    }
                    val request = OneTimeWorkRequest.Builder(GalleryPublicationWorker::class.java)
                        .setInputData(input.build()).build()
                    check(state.edit().putString(name, request.id.toString()).commit())
                    manager.enqueueUniqueWork(name, ExistingWorkPolicy.KEEP, request)
                        .result.get(10, TimeUnit.SECONDS)
                    request.id
                }
                ui.post {
                    if (detached) complete(ExportOutcome.error(DEFERRED, null))
                    else Watch(manager, id, complete).start()
                }
            } catch (_: IllegalArgumentException) {
                ui.post { complete(ExportOutcome.error("INVALID_ARGS", null)) }
            } catch (_: Exception) {
                // Sans prise en charge confirmée, laisser la ligne SQLite en attente.
                ui.post { complete(ExportOutcome.error(DEFERRED, null)) }
            }
        }
    }

    fun cancel(key: String, reply: (Boolean) -> Unit) {
        commands.execute {
            val confirmed = runCatching {
                val name = jobName(key)
                val manager = WorkManager.getInstance(app)
                val state = app.publicationState()
                val history = manager.getWorkInfosForUniqueWork(name).get(10, TimeUnit.SECONDS)
                val work = history.firstOrNull { !it.state.isFinished }
                // Une ligne peut attendre dans la file Dart avant même sa première
                // demande native. Une sortie déjà publiée par la version 126 n'a
                // pas de WorkInfo : retrouver son nom à partir de id-début-fichier.
                val file = key.split('-', limit = 3).getOrNull(2)?.substringBeforeLast('.')
                val alreadyVisible = work == null && (history.any { it.state == WorkInfo.State.SUCCEEDED } ||
                    (file != null && GalleryStore(app).isPublished(galleryName(app, file, key))))
                // Une vidéo déjà visible n'est jamais supprimée. Le bouton renvoie
                // false si elle a été validée avant que l'annulation n'obtienne le verrou.
                val accepted = synchronized(visibilityLock) {
                    val token = state.getString(name, null)
                    when {
                        token == CANCELLED -> true
                        alreadyVisible || token == SAVED -> false
                        work != null && token != work.id.toString() -> false
                        else -> state.edit().putString(name, CANCELLED).commit()
                    }
                }
                if (accepted && work != null) {
                    // Le marqueur durable empêche aussi une reprise après redémarrage.
                    manager.cancelWorkById(work.id).result.get(10, TimeUnit.SECONDS)
                }
                accepted
            }.getOrDefault(false)
            ui.post { reply(confirmed) }
        }
    }

    fun detach() {
        detached = true
        watchers.toList().forEach { it.run() }
    }

    /** Ne pas retenir un moteur indéfiniment quand le système diffère le travail. */
    private inner class Watch(
        manager: WorkManager, id: UUID, private val complete: (ExportOutcome) -> Unit,
    ) : Observer<WorkInfo?>, Runnable {
        private val live = manager.getWorkInfoByIdLiveData(id)

        fun start() {
            watchers.add(this)
            ui.postDelayed(this, AWAIT_START_MS)
            live.observeForever(this)
        }

        override fun onChanged(value: WorkInfo?) {
            if (value == null) return
            when (value.state) {
                WorkInfo.State.SUCCEEDED -> finish(ExportOutcome.success())
                WorkInfo.State.FAILED -> finish(ExportOutcome.error(
                    value.outputData.getString("code") ?: "EXPORT_FAILED",
                    value.outputData.getString("message"),
                ))
                WorkInfo.State.CANCELLED -> finish(ExportOutcome.error(CANCELLED, null))
                WorkInfo.State.RUNNING -> {
                    ui.removeCallbacks(this)
                    ui.postDelayed(this, MAX_DURATION_MS + AWAIT_START_MS)
                }
                else -> {
                    ui.removeCallbacks(this)
                    ui.postDelayed(this, AWAIT_START_MS)
                }
            }
        }

        override fun run() = finish(ExportOutcome.error(DEFERRED, null))

        private fun finish(outcome: ExportOutcome) {
            if (!watchers.remove(this)) return
            ui.removeCallbacks(this)
            live.removeObserver(this)
            complete(outcome)
        }
    }
}
