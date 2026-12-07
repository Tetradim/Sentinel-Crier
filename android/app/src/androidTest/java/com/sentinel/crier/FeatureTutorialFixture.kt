package com.sentinel.crier

import androidx.test.platform.app.InstrumentationRegistry

internal fun setFeatureTutorialSeen(seen:Boolean) {
 val context=InstrumentationRegistry.getInstrumentation().targetContext
 val preferences=context.getSharedPreferences(FeatureTutorial.PREFERENCES,0)
 check(preferences.edit().putBoolean(FeatureTutorial.SEEN,seen).commit())
}
