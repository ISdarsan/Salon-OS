import { LogOut } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useAuth } from '@/features/auth/useAuth'
import { useSession } from '@/features/session/useSession'
import { isSupportedLanguage, LANGUAGE_LABELS, setLanguage, SUPPORTED_LANGUAGES, type Language } from '@/i18n'

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  const letters = parts.length > 1 ? [parts[0], parts[parts.length - 1]] : [parts[0]]
  return letters
    .map((part) => (part ? Array.from(part)[0] : ''))
    .join('')
    .toUpperCase()
}

export function UserMenu() {
  const { t, i18n } = useTranslation()
  const { signOut, session } = useAuth()
  const { state } = useSession()

  const profile = state.status === 'ready' ? state.me.profile : null
  const displayName = profile?.full_name ?? profile?.email ?? session?.user.email ?? t('common.unknownUser')
  const email = profile?.email ?? session?.user.email ?? null
  const language: Language = isSupportedLanguage(i18n.language) ? i18n.language : 'en'

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button variant="ghost" size="icon" className="rounded-full" />}
        aria-label={t('common.userMenu')}
      >
        <Avatar>
          <AvatarFallback>{initialsOf(displayName)}</AvatarFallback>
        </Avatar>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuGroup>
          <DropdownMenuLabel className="space-y-0.5">
            <span className="block truncate text-sm font-medium text-foreground">{displayName}</span>
            {email && email !== displayName ? (
              <span className="block truncate text-xs font-normal">{email}</span>
            ) : null}
          </DropdownMenuLabel>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuLabel>{t('common.language')}</DropdownMenuLabel>
          <DropdownMenuRadioGroup
            value={language}
            onValueChange={(value) => {
              if (isSupportedLanguage(value)) void setLanguage(value)
            }}
          >
            {SUPPORTED_LANGUAGES.map((code) => (
              <DropdownMenuRadioItem key={code} value={code} lang={code}>
                {LANGUAGE_LABELS[code]}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => void signOut()}>
          <LogOut className="size-4" aria-hidden="true" />
          {t('common.signOut')}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
