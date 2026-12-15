package com.sentinel.crier
import org.json.JSONObject
import java.time.Instant
class Engine(private val journal:IntentStore,private val config:JSONObject,private val broker:BrokerPort=Broker(config),private val clock:()->Instant={ Instant.now() },entryClock:EntryClock?=null,private val monotonic:()->Long={System.nanoTime()/1000000},private val paused:()->Boolean) {
 private val reconciler=OrderReconciler(journal,config,broker,monotonic)
 fun reconnect() = reconciler.reconnect()
 private val entryTime=entryClock ?: EntryClock(clock)
 private val freshlyReconciled get()=reconciler.freshlyReconciled
 private val reconciliationError get()=reconciler.reconciliationError
 val reconciliationHealthy get()=reconciler.reconciliationHealthy

 private fun cancelRejectedEntry(e:JSONObject,trade:String,seq:Int) {
  if(config.getString("role")!="host") return
  synchronized(journal) {
   if(journal.revision(trade)==Pair(seq,false)) {
    journal.create("cancel",e.getString("symbol"),e.getString("asset"),e.getInt("quantity"),e.getString("limit_price"),e.getString("environment"),trade)
   }
  }
 }

 private val terminal=setOf("filled","canceled","expired","rejected","replaced","superseded")
 fun step(e:JSONObject) {
  broker.observeIntent(e)
  journal.diagnostic(e.getString("event_id"),"execution_started","Account validation and reconciliation")
  val trade=e.getString("trade_id"); val seq=e.getInt("sequence"); val action=e.getString("action")
  val retry=if(action=="exit") journal.orders(trade).firstOrNull {
   it.sequence==seq && journal.meta("exit_retry_at:${it.client}").isNotBlank()
  } else null
  val retryAt=retry?.let { journal.meta("exit_retry_at:${it.client}").toLongOrNull() }
  if(retryAt!=null && clock().toEpochMilli()<retryAt) return
  val reconciled=reconcile(e)
  val orders=journal.orders(trade)
  val revision=journal.revision(trade)
  val received=LivePolicy.validateSnapshot(journal.policy(trade))
  val snapshot=if(!received.getBoolean("legacy") && received.getString("account").isBlank()) LivePolicy.validateSnapshot(journal.bindPolicyAccount(trade,config.getString("account"))) else received
  val advanced=!snapshot.getBoolean("legacy")
  val timerClosed=journal.meta("entry_closed:$trade")=="true"
  val shouldCancel=timerClosed || action in setOf("replace","cancel","exit") || seq<revision.first || revision.second
  if(shouldCancel) {
   for(o in orders.filter { it.side=="buy" && it.state !in terminal && it.client in freshlyReconciled && (it.sequence!=seq || action in setOf("cancel","exit") || revision.second || timerClosed) }) {
    val lastAttempt=journal.meta("cancel_attempt_ms:${o.client}").toLongOrNull()
    val now=clock().toEpochMilli()
    if(o.state!="pending_cancel" && (lastAttempt==null || now-lastAttempt>=5000)) {
     journal.setMeta("cancel_attempt_ms:${o.client}",now.toString())
     journal.setMeta("cancel:${o.client}","requested")
     journal.state(o.client,"cancel_unknown")
     journal.diagnostic(e.getString("event_id"),"cancel_requested",o.client)
     BrokerLifecycleFence.interrupted()
     broker.cancel(o.broker)
    }
   }
   if(orders.any { it.side=="buy" && it.state !in terminal }) { reconciliationError?.let { throw it }; return }
  }
  if(!reconciled) { reconciliationError?.let { throw it }; return }
  if(seq<revision.first || action=="cancel" || (timerClosed && action!="exit")) { journal.mark(e.getString("event_id"),false); return }
  val sell=action=="exit"
  val filled=orders.filter { it.side=="buy" }.sumOf { it.filled }
  val sold=orders.filter { it.side=="sell" }.sumOf { it.filled }
  val own=orders.lastOrNull { it.sequence==seq }
  val retryRefusedExit=own!=null && own.client==retry?.client && own.state=="rejected"
  if(own!=null && !(sell && (own.state=="filled" || retryRefusedExit))) {
   if(own.state in terminal) {
    if(sell && own.state!="filled") journal.setMeta("status","Exit stopped: ${own.state}. Inspect broker and create a new exit revision if needed.")
    if(own.state=="rejected" && !sell) cancelRejectedEntry(e,trade,seq)
    journal.mark(e.getString("event_id"),false)
   }
   return
  }
  if(!sell) {
   val sample=entryTime.read() ?: run { journal.diagnostic(e.getString("event_id"),"entry_deferred","clock_changed"); journal.setMeta("status","New entries deferred: check device time and reconnect. Cancel/exit handling remains active."); return }
   val now=sample.effective; val created=Instant.parse(e.getString("created_at"))
   if(sample.wall<created) { journal.diagnostic(e.getString("event_id"),"entry_deferred","future_created_at"); return }
   val age=java.time.Duration.between(created,now).seconds
   val maxAge=config.optInt("age",10)
   val entriesPaused=paused()
   val skipReason=when {
    entriesPaused -> "entries_paused"
    now>=Instant.parse(e.getString("expires_at")) -> "expired"
    now>created.plusSeconds(maxAge.toLong()) -> "max_age"
    e.getInt("quantity")>config.optInt("maxQuantity",1000) -> "max_quantity"
    !Policy.canEnter(revision.second,entriesPaused,seq,revision.first,age,maxAge) -> "age_or_revision_limit"
    else -> null
   }
   if(skipReason!=null) {
    journal.diagnostic(e.getString("event_id"),"entry_skipped",skipReason)
    journal.mark(e.getString("event_id"),false)
    return
   }
  }
  if(orders.any { it.state !in terminal }) return
  var desiredExitDue=0
  val remaining=e.getInt("quantity")-orders.filter { it.sequence==seq && it.side=="sell" }.sumOf { it.filled }
  var plan:JSONObject?=null
  val qty=if(advanced) {
   LivePolicy.requireBinding(snapshot,config,e)
   require(filled>=sold) { "Inconsistent fill journal" }
   val policy=LivePolicy.validate(snapshot.getJSONObject("policy"))
   if(sell) {
    val due=when(policy.getString("exit_mode")) {
     "close_tracked"->filled-sold
     "proportional"->{ val history=journal.sourceEvents(trade); require(history.lastOrNull()?.getInt("sequence")==seq); val (denominator,numerator)=LivePolicy.sourceIntent(history); filled*numerator/denominator-sold }
     else->remaining
    }
    desiredExitDue=due.coerceAtLeast(0)
    if(desiredExitDue==0) 0 else {
     plan=JSONObject().put("binding",broker.binding(e)).put("price",Policy.price(e.getString("limit_price"),config.optString("mode","exact_limit"),true,config.optInt("bps",100),config.optString("amount","0.02")) ?: JSONObject.NULL)
     Policy.exitQuantity(desiredExitDue,filled,sold,broker.holdings(e.getString("symbol")))
    }
   } else {
    // Quantity-only recovery remains available for exits; new buys require every prior plan.
    for(previous in orders.filter { it.side=="buy" }) {
     val original=journal.sourceEvents(trade).singleOrNull { it.getInt("sequence")==previous.sequence } ?: throw IllegalArgumentException("Prior buy source event missing")
     require(original.getString("action") in setOf("enter","replace"))
     val prior=JSONObject(journal.meta("plan:$trade:${previous.sequence}").ifBlank { throw IllegalArgumentException("Prior buy plan missing") })
     LivePolicy.validatePlan(prior,snapshot,original,filled)
     require(previous.filled<=prior.getInt("target")) { "Prior buy contradicts frozen target" }
    }
    val key="plan:$trade:$seq"; val existing=journal.meta(key)
    plan=if(existing.isNotBlank()) JSONObject(existing) else {
     val binding=broker.binding(e)
     val pricingBasis=JSONObject().put("mode",config.optString("mode","exact_limit")).put("bps",config.optInt("bps",100)).put("amount",config.optString("amount","0.02"))
     val price=Policy.price(e.getString("limit_price"),pricingBasis.getString("mode"),false,pricingBasis.getInt("bps"),pricingBasis.getString("amount"))
     val cost=if(policy.getString("mode")=="budget" || !policy.isNull("max_entry_notional")) LivePolicy.spent(journal,orders,binding.getInt("multiplier")) else java.math.BigDecimal.ZERO
     val target=LivePolicy.target(policy,e.getInt("quantity"),price,binding.getInt("multiplier"),filled,cost)
     JSONObject().put("event",JSONObject(e.toString())).put("snapshot",JSONObject(snapshot.toString())).put("binding",binding).put("price",price ?: JSONObject.NULL).put("pricing",pricingBasis).put("target",target).put("baseline_bought",filled).put("baseline_spent",cost.toPlainString()).also { journal.setMeta(key,it.toString()); journal.setMeta("status","Frozen local target: $target units for $trade revision $seq") }
    }
    LivePolicy.validatePlan(plan!!,snapshot,e,filled)
    require(IncomingProtocol.sameEvent(plan!!.getJSONObject("event"),e)) { "Frozen event changed" }
    require(LivePolicy.equivalent(plan!!.getJSONObject("snapshot"),snapshot)) { "Policy snapshot contradicts frozen plan" }
    LivePolicy.requireBinding(plan!!.getJSONObject("snapshot"),config,e)
    val target=plan!!.getInt("target")
    require(target in 0..policy.getInt("max_local_quantity"))
    if(policy.getString("mode")=="budget" || !policy.isNull("max_entry_notional")) {
     val unit=plan!!.getString("price").toBigDecimal().multiply(plan!!.getJSONObject("binding").getInt("multiplier").toBigDecimal())
     val spent=LivePolicy.spent(journal,orders,plan!!.getJSONObject("binding").getInt("multiplier"))
     val projected=spent.add(unit.multiply((target-filled).coerceAtLeast(0).toBigDecimal()))
     if(policy.getString("mode")=="budget") require(projected<=policy.getString("budget").toBigDecimal()) { "Budget exceeded" }
     if(!policy.isNull("max_entry_notional")) require(projected<=policy.getString("max_entry_notional").toBigDecimal()) { "Notional exceeded" }
    }
    (target-filled).coerceAtLeast(0)
   }
  } else if(sell) { desiredExitDue=remaining.coerceAtLeast(0); if(desiredExitDue==0) 0 else Policy.exitQuantity(remaining,filled,sold,broker.holdings(e.getString("symbol"))) } else (e.getInt("quantity")-filled).coerceAtLeast(0)
  if(qty==0 && sell && desiredExitDue>0 && filled>sold) return
  if(qty==0) { journal.mark(e.getString("event_id"),false); return }
  val ordinal=orders.count { it.sequence==seq && it.side=="sell" }
  val client=broker.clientOrderId(e,ordinal,sell)
  synchronized(journal) {
   val latest=journal.revision(trade)
   if(latest.first!=seq || (!sell && latest.second)) return
   journal.setMeta("quantity:$client",qty.toString())
   journal.unknown(client,trade,seq,if(sell) "sell" else "buy")
  }
  fun pricing()=Triple(config.optString("mode","exact_limit"),config.optInt("bps",100),config.optString("amount","0.02"))
  val submittedPricing=pricing()
  var refused="revision_changed"
  val dispatchCheck:()->Boolean = {
   if(advanced) { try { LivePolicy.requireBinding(snapshot,config,e) } catch(_:Exception) { throw Superseded() } }

   val current=journal.revision(trade)
   if(current.first!=seq) false else if(pricing()!=submittedPricing) { refused="pricing_changed"; false } else if(sell) true else {
    val sample=entryTime.read()
    val created=Instant.parse(e.getString("created_at")); val expiry=Instant.parse(e.getString("expires_at"))
    refused=when { sample==null->"clock_changed"; journal.meta("entry_closed:$trade")=="true"->"entry_timed_out"; current.second->"invalidated"; paused()->"entries_paused"; sample.wall<created->"future_created_at"; sample.effective>=expiry->"expired"; sample.effective>created.plusSeconds(config.optInt("age",10).toLong())->"max_age"; e.getInt("quantity")>config.optInt("maxQuantity",1000) || (advanced && e.getInt("quantity")>snapshot.getJSONObject("policy").getInt("max_source_quantity"))->"max_quantity"; else->"" }
    refused.isEmpty()
   }
  }
  try { val result=if(advanced) broker.submitPlanned(e,client,qty,sell,plan!!,dispatchCheck) else broker.submit(e,client,qty,sell,dispatchCheck)
   OrderObservation.validate(result,client,e.getString("symbol"),if(sell) "sell" else "buy",qty,0); reconciler.submitted(client); journal.update(client,result) }
  catch(_:Superseded) { journal.state(client,"superseded"); journal.diagnostic(e.getString("event_id"),"broker_not_submitted",refused); journal.setMeta("status","Not submitted before dispatch: $refused. Journal retained; use a new revision if needed.") }
  catch(error:HttpError) {
   if(error.status in definitiveOrderRefusals) {
    if(sell && error.status==429 && retry==null) {
     val delay=if(error.retryAfter>0) error.retryAfter.coerceAtMost(86400) else 5
     journal.setMeta("exit_retry_at:$client",clock().plusSeconds(delay).toEpochMilli().toString())
    }
    journal.setMeta("known_local_refusal:$client","http_${error.status}")
    journal.state(client,"rejected")
    if(!sell) cancelRejectedEntry(e,trade,seq)
   }
   throw error
  }
 }
 fun reconcile(e:JSONObject):Boolean=reconciler.reconcile(e)
}
