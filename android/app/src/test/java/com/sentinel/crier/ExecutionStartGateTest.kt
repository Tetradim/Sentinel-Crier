package com.sentinel.crier

import org.junit.Assert.*
import org.junit.Test

class ExecutionStartGateTest {
 @Test fun queuedStartCannotSurviveLogout() {
  val gate=ExecutionStartGate(); val ticket=gate.reserve()
  assertTrue(gate.active); gate.stop(true)
  assertFalse(gate.claim(ticket,Any(),true)); assertFalse(gate.active)
  try { gate.reserve(); fail("Logout must block starts") } catch(_:IllegalStateException) {}
  gate.finishLogout(); assertFalse(gate.claim(ticket,Any(),true))
  assertTrue(gate.claim(gate.reserve(),Any(),true))
 }
 @Test fun followReviewCannotEnableAfterStopOrDrain() {
  val gate=ExecutionStartGate()
  val worker=Any()
  assertTrue(gate.claim(gate.reserve(),worker,true))
  val reviewed=gate.revision
  var enabled=false
  gate.stop()
  assertThrows(IllegalStateException::class.java) { gate.confirm(reviewed) { enabled=true } }
  gate.drained(worker)
  assertThrows(IllegalStateException::class.java) { gate.confirm(reviewed) { enabled=true } }
  assertFalse(enabled)
  gate.confirm(gate.revision) { enabled=true }
  assertTrue(enabled)
 }
 @Test fun oldDrainDoesNotClearNewWorkerAndDisabledStartIsRejected() {
  val gate=ExecutionStartGate(); val old=Any(); val next=Any()
  assertTrue(gate.claim(gate.reserve(),old,true)); gate.stop()
  val ticket=gate.reserve(); assertFalse(gate.claim(ticket,next,false))
  assertTrue(gate.claim(ticket,next,true)); gate.drained(old); assertTrue(gate.active)
  gate.drained(next); assertFalse(gate.active)
 }
 @Test fun stopRevokesMutationAdmissionBeforeTheWorkerDrains() {
  val gate=ExecutionStartGate(); val worker=Any(); assertTrue(gate.claim(gate.reserve(),worker,true)); assertTrue(gate.permits(worker))
  gate.stop(); assertTrue(gate.active); assertFalse(gate.permits(worker)); gate.drained(worker); assertFalse(gate.permits(worker))
 }
}
