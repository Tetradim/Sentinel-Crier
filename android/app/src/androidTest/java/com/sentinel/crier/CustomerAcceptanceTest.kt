package com.sentinel.crier
import android.Manifest
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.TextView
import androidx.test.core.app.ActivityScenario
import androidx.test.espresso.Espresso.onView
import androidx.test.espresso.matcher.RootMatchers.isDialog
import androidx.test.espresso.action.ViewActions.click
import androidx.test.espresso.action.ViewActions.scrollTo
import androidx.test.espresso.assertion.ViewAssertions.matches
import androidx.test.espresso.matcher.ViewMatchers.isDisplayed
import androidx.test.espresso.matcher.ViewMatchers.withText
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.rule.GrantPermissionRule
import androidx.test.platform.app.InstrumentationRegistry
import org.hamcrest.CoreMatchers.containsString
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CustomerAcceptanceTest {
 @get:Rule val notifications:GrantPermissionRule=GrantPermissionRule.grant(Manifest.permission.POST_NOTIFICATIONS)
 @Before fun dismissFirstRunTutorialForExistingJourneys() {
  setFeatureTutorialSeen(true)
 }
 @Test fun featureTutorialOpensOnceAndCanBeReopenedFromAccount() {
  val context=InstrumentationRegistry.getInstrumentation().targetContext
  val title=context.getString(R.string.feature_tutorial_title)
  val close=context.getString(R.string.feature_tutorial_done)
  setFeatureTutorialSeen(false)
  ActivityScenario.launch(MainActivity::class.java).use { scenario ->
   var originalPurpose=""
   var originalEnabled=false
   scenario.onActivity {
    originalPurpose=it.getSharedPreferences("journey",0).getString("purpose","") ?: ""
    originalEnabled=it.getSharedPreferences("controls",0).getBoolean("enabled",false)
   }
   onView(withText(title)).inRoot(isDialog()).check(matches(isDisplayed()))
   onView(withText(close)).inRoot(isDialog()).perform(click())
   scenario.recreate()
   onView(withText("Account")).perform(click())
   onView(withText(R.string.feature_tutorial_open)).perform(scrollTo(),click())
   onView(withText(title)).inRoot(isDialog()).check(matches(isDisplayed()))
   onView(withText(close)).inRoot(isDialog()).perform(click())
   scenario.onActivity {
    assertEquals(originalPurpose,it.getSharedPreferences("journey",0).getString("purpose",""))
    assertEquals(originalEnabled,it.getSharedPreferences("controls",0).getBoolean("enabled",false))
    assertFalse(SyncService.active)
   }
  }
 }
 @Test fun optionalGuidesDoNotChoosePurposeOrStartWorkers() {
  ActivityScenario.launch(MainActivity::class.java).use { scenario ->
   var original=""
   scenario.onActivity { original=it.getSharedPreferences("journey",0).getString("purpose","") ?: ""; assertFalse(SyncService.active) }
   onView(withText("Account")).perform(click())
   for(title in listOf("Alerts only","Trade / share","Follow trades")) {
    onView(withText("Optional paper practice / support")).perform(scrollTo(),click())
    onView(withText(title)).inRoot(isDialog()).perform(click())
    onView(withText(containsString("Paper practice is optional"))).inRoot(isDialog()).check(matches(isDisplayed()))
    onView(withText("Return to setup")).inRoot(isDialog()).perform(click())
   }
   scenario.onActivity { assertEquals(original,it.getSharedPreferences("journey",0).getString("purpose","")); assertFalse(SyncService.active) }
  }
 }
 @Test fun editableFieldsHaveNativeLabelAssociationsAndHints() {
  ActivityScenario.launch(MainActivity::class.java).use { scenario -> scenario.onActivity { activity ->
   val views=mutableListOf<View>()
   fun collect(view:View) { views.add(view); if(view is ViewGroup) for(i in 0 until view.childCount) collect(view.getChildAt(i)) }
   collect(activity.findViewById(android.R.id.content))
   val inputs=views.filterIsInstance<EditText>(); assertTrue(inputs.isNotEmpty())
   for(input in inputs) {
    assertNotEquals(View.NO_ID,input.id); assertFalse(input.hint.isNullOrBlank())
    assertTrue(views.filterIsInstance<TextView>().any { it!==input && it.labelFor==input.id && it.text.toString()==input.hint.toString() })
   }
  } }
 }
}
