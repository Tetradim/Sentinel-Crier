package com.sentinel.crier

import org.json.JSONObject

/** The saved receiver settings shown for confirmation, and the settings they authorize. */
internal class FollowerEnableReview(config:JSONObject) {
 private val reviewed=JSONObject(config.toString())

 val message:String
 init {
  require(reviewed.optString("role")=="follower")
  val account=reviewed.optString("account")
  val environment=reviewed.optString("environment")
  require(account.isNotBlank() && environment in setOf("paper","live")) { "Save and verify a Receive connection first" }
  val policy=LivePolicy.selected(reviewed)
  val sizing=when(policy?.optString("mode")) {
   "fixed" -> "${policy.getInt("fixed_quantity")} shares or contracts per trade."
   "ratio" -> {
    val percent=policy.getInt("ratio_bps").toBigDecimal().movePointLeft(2).stripTrailingZeros().toPlainString()
    "$percent% of host units, rounded down."
   }
   "budget" -> "Up to USD ${policy.getString("budget")} in cumulative buy premiums per trade."
   else -> "Match host units."
  }
  val seconds=policy?.optInt("entry_timeout_seconds",0) ?: 0
  val timeout=if(seconds>0) "$seconds seconds after broker acknowledgment."
   else "${LivePolicy.DEFAULT_OPTION_ENTRY_TIMEOUT_SECONDS} seconds for options. Stocks use day orders."
  message="Alpaca account ending in ${account.takeLast(4)} · ${environment.uppercase()}\nSizing: $sizing\nOrder timeout: $timeout"
 }

 fun matches(current:JSONObject):Boolean=LivePolicy.equivalent(reviewed,current)
}
