import type { Translations } from './en'

type DeepPartial<T> = { [K in keyof T]?: T[K] extends object ? DeepPartial<T[K]> : T[K] }

/**
 * Malayalam (മലയാളം) — intentionally PARTIAL. It exists to prove the localisation architecture
 * (language switching, fallback to English, Malayalam script rendering). These strings are draft
 * translations and need review by a native speaker before customer-facing use. Missing keys fall
 * back to English.
 */
export const ml: DeepPartial<Translations> = {
  common: {
    loading: 'ലോഡ് ചെയ്യുന്നു…',
    retry: 'വീണ്ടും ശ്രമിക്കുക',
    signOut: 'സൈൻ ഔട്ട്',
    language: 'ഭാഷ',
    notifications: 'അറിയിപ്പുകൾ',
    noNotifications: 'പുതിയ അറിയിപ്പുകളൊന്നുമില്ല.',
    backToHome: 'ഹോമിലേക്ക് മടങ്ങുക',
  },
  nav: {
    branches: 'ശാഖകൾ',
    portal: {
      owner: 'ഉടമ',
      staff: 'ജീവനക്കാർ',
      customer: 'ഉപഭോക്താവ്',
    },
  },
  auth: {
    signInTitle: 'SalonOS-ലേക്ക് സൈൻ ഇൻ ചെയ്യുക',
    signIn: 'സൈൻ ഇൻ',
    email: 'ഇമെയിൽ',
    password: 'പാസ്‌വേഡ്',
  },
  branchSwitcher: {
    label: 'ശാഖ',
    allBranches: 'എല്ലാ ശാഖകളും',
  },
  branches: {
    title: 'ശാഖകൾ',
  },
  pages: {
    notFound: {
      title: 'പേജ് കണ്ടെത്തിയില്ല',
    },
  },
}
