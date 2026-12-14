package com.sentinel.crier

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import java.time.Instant

internal object BugReport {
 private const val recipient = "signallab@signalforgelab.com"
 private const val subject = "Sentinel Crier bug report"
 private val states = setOf("healthy", "degraded", "blocked", "idle", "stopped", "waiting", "stale", "clock_changed")
 private val stages = setOf(
  "sender", "receiver", "execution_started", "entry_skipped", "entry_deferred",
  "entry_timed_out", "order_dispatch", "cancel_dispatch", "broker_response",
  "broker_reconciled", "broker_not_submitted", "broker_rejected", "relay_accepted",
  "relay_rejected", "execution_pending", "reconciled"
 )

 class Failures {
  private val events = ArrayDeque<Pair<String,String>>()

  @Synchronized fun record(error:Exception) {
   val code = when(error) {
    is HttpError -> if(error.status in 100..599) "http_${error.status}" else "operation_failed"
    is java.io.IOException -> "network_or_storage_error"
    else -> "operation_failed"
   }
   if(events.size==12) events.removeFirst()
   events.addLast(Instant.now().toString() to code)
  }

  @Synchronized fun snapshot():List<Pair<String,String>> = events.toList()
 }

 fun make(version:String, health:List<ComponentHealth.Row>, unavailable:Boolean,
          recent:List<Pair<String,String>>?, failures:List<Pair<String,String>> = emptyList(),
          now:Instant=Instant.now()):String {
  val events = (recent.orEmpty().filter { it.second in stages } + failures)
   .mapNotNull { (at,stage) -> runCatching { Instant.parse(at) to stage }.getOrNull() }
   .sortedByDescending { it.first }.take(12)
  return buildList {
   addAll(listOf("What happened?", "", "Steps to reproduce:", "",
    "Sentinel Crier $version · Android", "Collected at $now", "", "Selected connection health"))
   if(unavailable) add("Health history may be incomplete.")
   for(row in health.filter { it.component in ComponentHealth.labels }) {
    val last=row.lastSuccess?.let { " · last success ${Instant.ofEpochMilli(it)}" }.orEmpty()
    val state=row.state.takeIf { it in states } ?: "unknown"
    val reason=row.reason?.takeIf { it in ComponentHealth.reasons } ?: "not_checked"
    add("${row.component} · $state · $reason$last")
   }
   addAll(listOf("", "Recent diagnostics (newest first)"))
   if(recent==null) add("Execution journal unavailable.")
   if(events.isEmpty()) add("No recent diagnostics recorded.")
   else addAll(events.map { (at,stage) -> "$at $stage" })
  }.joinToString("\n")
 }

 fun preview(activity:Activity, report:String) {
  AlertDialog.Builder(activity)
   .setTitle("Report a Bug")
   .setMessage("Review before emailing $recipient.\n\n$report")
   .setNegativeButton("Close",null)
   .setNeutralButton("Copy Report") { _,_ ->
    val clipboard=activity.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    clipboard.setPrimaryClip(ClipData.newPlainText(subject,report))
   }
   .setPositiveButton("Open Email Draft") { _,_ ->
    val uri=Uri.parse("mailto:$recipient?subject=${Uri.encode(subject)}&body=${Uri.encode(report)}")
    runCatching { activity.startActivity(Intent(Intent.ACTION_SENDTO,uri)) }.onFailure {
     preview(activity,report)
     Toast.makeText(activity,"Copy the report and email it to $recipient.",Toast.LENGTH_LONG).show()
    }
   }.show()
 }
}
