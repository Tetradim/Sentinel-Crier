package com.sentinel.crier

import android.app.Activity
import android.app.AlertDialog

internal object FeatureTutorial {
 const val PREFERENCES="feature-tutorial"
 const val SEEN="seen"

 fun showOnFirstLaunch(activity:Activity,afterDismiss:()->Unit):Boolean {
  val preferences=activity.getSharedPreferences(PREFERENCES,Activity.MODE_PRIVATE)
  if(preferences.getBoolean(SEEN,false)) return false
  show(activity,afterDismiss)
  preferences.edit().putBoolean(SEEN,true).apply()
  return true
 }

 fun show(activity:Activity,afterDismiss:()->Unit={},onReport:(()->Unit)?=null) {
  val dialog = AlertDialog.Builder(activity)
   .setTitle(R.string.feature_tutorial_title)
   .setMessage(activity.getText(R.string.feature_tutorial_message))
   .setPositiveButton(R.string.feature_tutorial_done,null)
   .setOnDismissListener { afterDismiss() }
  if(onReport!=null) dialog.setNeutralButton("Report a Bug") { _,_ -> onReport() }
  dialog.show()
 }
}
