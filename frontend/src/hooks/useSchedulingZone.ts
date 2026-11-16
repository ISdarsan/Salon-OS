import { useBranch } from '@/features/branch/useBranch'
import { deviceTimeZone } from '@/lib/datetime'

/**
 * The time zone scheduling screens display in: the selected branch's configured zone, otherwise the device's
 * (and `isDeviceZone` is true so the screen can say so).
 */
export function useSchedulingZone(branchTimeZone?: string | null) {
  const { selectedBranch } = useBranch()
  const configured = branchTimeZone ?? selectedBranch?.timezone ?? null
  return {
    timeZone: configured ?? deviceTimeZone(),
    isDeviceZone: configured === null,
    branchTimeZone: configured,
  }
}
