package com.sentinel.crier

import org.json.JSONObject

/** Reconciles retained identities before execution can size or dispatch another mutation. */
class OrderReconciler(
 private val journal:IntentStore,
 private val config:JSONObject,
 private val broker:BrokerPort,
 private val monotonic:()->Long
) {
 private val submittedHere=mutableSetOf<String>()
 private var timerSession=java.util.UUID.randomUUID().toString()
 fun reconnect() { timerSession=java.util.UUID.randomUUID().toString() }
 fun submitted(client:String) { submittedHere.add(client) }
 val freshlyReconciled=mutableSetOf<String>()
 var reconciliationError:Exception?=null; private set
 var reconciliationHealthy=false; private set
 private val terminal=setOf("filled","canceled","expired","rejected","replaced","superseded")
 /** Refresh broker-backed evidence, including terminal mutations, at each pending execution boundary. */
 fun reconcile(e:JSONObject):Boolean {
  reconciliationHealthy=false; reconciliationError=null; freshlyReconciled.clear()
  BrokerLifecycleFence.interrupted()
  require(broker.account()==config.getString("account")) { "Account changed" }
  var healthy=true
  for(o in journal.orders(e.getString("trade_id"))) {
   if(o.broker.isBlank() && o.filled==0) {
    if(o.state=="superseded") continue
    if(o.state in setOf("unknown","rejected")) {
     val refusal=journal.meta("known_local_refusal:${o.client}")
     val retryRecorded=journal.meta("exit_retry_at:${o.client}").toLongOrNull()!=null
     if(retryRecorded || refusal=="http_429" || (o.state=="rejected" && definitiveOrderRefusals.any { refusal=="http_$it" })) {
      if(o.state=="unknown") journal.state(o.client,"rejected")
      continue
     }
    }
   }
   try {
   BrokerLifecycleFence.interrupted()
   if(o.broker.isBlank() && o.filled==0 && broker.locallyRefused(o.client)) {
    journal.state(o.client,"superseded")
    journal.diagnostic(e.getString("event_id"),"broker_not_submitted","Durable account bank refusal recovered")
    continue
   }
   val remote=broker.order(o.client)
   BrokerLifecycleFence.interrupted()
   if(remote==null) { healthy=false; journal.diagnostic(e.getString("event_id"),"reconciliation_wait","Broker outcome unknown; submission blocked"); continue }
   OrderObservation.validate(remote,o.client,e.getString("symbol"),o.side,journal.meta("quantity:${o.client}").toIntOrNull(),o.filled,o.broker)
   val snapshot=journal.policy(e.getString("trade_id"))
   var timer:String?=null
   val configuredSeconds=snapshot.optJSONObject("policy")?.optInt("entry_timeout_seconds",0) ?: 0
   val seconds=if(configuredSeconds>0) configuredSeconds else if(config.optString("role")=="follower" && e.getString("asset")=="option") LivePolicy.DEFAULT_OPTION_ENTRY_TIMEOUT_SECONDS else 0
   val status=remote.getString("status")
   if(seconds>0 && o.side=="buy" && status !in terminal && status!="pending_new") {
    val key="timer:${o.client}"; val old=journal.meta(key)
    val acknowledged=if(old.isBlank()) JSONObject().put("session",timerSession).put("mono",monotonic()) else JSONObject(old)
    val elapsed=monotonic()-acknowledged.getLong("mono")
    if((old.isBlank() && o.broker.isNotBlank() && o.state!="pending_new" && o.client !in submittedHere) ||
       acknowledged.getString("session")!=timerSession || elapsed<0 || elapsed>=seconds*1000L) {
     journal.setMeta("entry_closed:${e.getString("trade_id")}","true")
     journal.diagnostic(e.getString("event_id"),"entry_timed_out","Working buy remainder is due for cancellation.")
    }
    timer=acknowledged.toString()
   }
   journal.updateObserved(o.client,remote,timer)
   if(timer!=null) submittedHere.remove(o.client)
   freshlyReconciled.add(o.client)
   } catch(error:Exception) {
    if(error is InterruptedException) { Thread.currentThread().interrupt(); throw error }
    if(error is Superseded || error is java.util.concurrent.CancellationException) throw error
    BrokerLifecycleFence.interrupted()
    healthy=false; if(reconciliationError==null) reconciliationError=error
    journal.diagnostic(e.getString("event_id"),"reconciliation_error","Broker evidence unavailable or invalid for ${o.client}; new submissions blocked")
   }
  }
  reconciliationHealthy=healthy; return healthy
 }
}
