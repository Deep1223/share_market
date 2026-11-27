import { createContext, useContext, type ReactNode } from 'react';
import { useLocalStorage } from '../hooks/useLocalStorage';
export type Profile = { displayName: string; workspaceName: string };
const DEFAULT: Profile = { displayName: 'Workspace owner', workspaceName: 'Personal workspace' };
const ProfileContext = createContext<{ profile: Profile; save: (value: Profile) => void } | null>(null);
export function ProfileProvider({ children }: { children: ReactNode }) {
  const [stored, setStored] = useLocalStorage<Profile>('candlecast:profile', DEFAULT);
  const profile = { displayName: typeof stored?.displayName === 'string' && stored.displayName.trim() ? stored.displayName.slice(0, 40) : DEFAULT.displayName,
    workspaceName: typeof stored?.workspaceName === 'string' && stored.workspaceName.trim() ? stored.workspaceName.slice(0, 40) : DEFAULT.workspaceName };
  return <ProfileContext.Provider value={{ profile, save: setStored }}>{children}</ProfileContext.Provider>;
}
export function useProfile() {
  const context = useContext(ProfileContext);
  if (!context) throw new Error('useProfile must be used within ProfileProvider');
  return context;
}
