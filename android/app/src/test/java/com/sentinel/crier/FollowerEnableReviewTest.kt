package com.sentinel.crier

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class FollowerEnableReviewTest {
 private fun follower(environment:String="paper")=JSONObject()
  .put("role","follower").put("environment",environment).put("account","verified-9472")
  .put("profile","legacy").put("url","https://relay.example").put("token","private-invitation")
  .put("key","private-key")

 @Test fun legacyReviewStatesAccountEnvironmentAndBrokerDayTimeout() {
  val review=FollowerEnableReview(follower())
  assertEquals(
   "Alpaca account ending in 9472 · PAPER\nSizing: Match host units.\nOrder timeout: 12 seconds for options. Stocks use day orders.",
   review.message
  )
 }

 @Test fun reviewUsesSavedPolicyAndKeepsCredentialsOutOfCopy() {
  val config=follower("live")
  val policy=JSONObject().put("mode","fixed").put("fixed_quantity",3).put("entry_timeout_seconds",120)
  config.put("execution_policy",policy)
  val review=FollowerEnableReview(config)
  assertEquals(
   "Alpaca account ending in 9472 · LIVE\nSizing: 3 shares or contracts per trade.\nOrder timeout: 120 seconds after broker acknowledgment.",
   review.message
  )
  assertFalse(review.message.contains("private"))
 }

 @Test fun reviewCannotAuthorizeAChangedRouteAccountPairingOrPolicy() {
  val config=follower()
  val review=FollowerEnableReview(config)
  assertTrue(review.matches(follower()))
  for((field,value) in listOf("profile" to "other-route","account" to "another-9472","token" to "different-pairing","environment" to "live")) {
   assertFalse(field,review.matches(follower().put(field,value)))
  }
  config.put("execution_policy",JSONObject().put("mode","source").put("entry_timeout_seconds",15))
  assertFalse(review.matches(config))
 }
}
