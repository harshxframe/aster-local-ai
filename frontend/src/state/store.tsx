import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode,
} from 'react'
import { api, ApiError } from '../lib/api'
import { configureStreams } from '../lib/streams'
import type { Conversation, Doc, Memory, Model, Project, RuntimeStatus, Settings } from '../lib/types'

export type View = 'chats' | 'projects' | 'memory' | 'documents' | 'about' | 'settings'

export interface Toast { id: number; message: string; tone: 'info' | 'success' | 'error' }

interface Store {
  ready: boolean
  bootError: string | null
  settings: Settings | null
  models: Model[]
  runtime: RuntimeStatus | null
  projects: Project[]
  conversations: Conversation[]
  memories: Memory[]
  documents: Doc[]
  view: View
  activeConversationId: string | null
  activeProjectId: string | null
  toasts: Toast[]

  setView: (view: View) => void
  openConversation: (id: string | null) => void
  openProject: (id: string | null) => void
  toast: (message: string, tone?: Toast['tone']) => void
  dismissToast: (id: number) => void

  refreshSettings: () => Promise<void>
  refreshModels: () => Promise<void>
  refreshProjects: () => Promise<void>
  refreshConversations: () => Promise<void>
  refreshMemories: () => Promise<void>
  refreshDocuments: () => Promise<void>

  saveSettings: (section: string, patch: Record<string, unknown>) => Promise<void>
  loadModel: (id: string) => Promise<void>
  newChat: (projectId?: string | null) => Promise<Conversation | null>
}

const StoreContext = createContext<Store | null>(null)

export function useStore(): Store {
  const store = useContext(StoreContext)
  if (!store) throw new Error('useStore must be used inside <StoreProvider>')
  return store
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false)
  const [bootError, setBootError] = useState<string | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [models, setModels] = useState<Model[]>([])
  const [runtime, setRuntime] = useState<RuntimeStatus | null>(null)
  const [projects, setProjects] = useState<Project[]>([])
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [memories, setMemories] = useState<Memory[]>([])
  const [documents, setDocuments] = useState<Doc[]>([])
  // Remember where the user was, so a reload (or a restart) puts them back
  // in the same chat instead of the home screen.
  const [view, setViewState] = useState<View>(
    () => (localStorage.getItem('aster.view') as View) || 'chats')
  const [activeConversationId, setActiveConversationId] = useState<string | null>(
    () => localStorage.getItem('aster.conversation'))
  const [activeProjectId, setActiveProjectId] = useState<string | null>(
    () => localStorage.getItem('aster.project'))
  const [toasts, setToasts] = useState<Toast[]>([])
  const toastId = useRef(0)

  const toast = useCallback((message: string, tone: Toast['tone'] = 'info') => {
    const id = ++toastId.current
    setToasts((current) => [...current, { id, message, tone }])
    window.setTimeout(() => setToasts((current) => current.filter((t) => t.id !== id)), 4600)
  }, [])
  const dismissToast = useCallback((id: number) => {
    setToasts((current) => current.filter((t) => t.id !== id))
  }, [])

  const guard = useCallback(async (work: () => Promise<void>, context: string) => {
    try { await work() } catch (error) {
      const message = error instanceof ApiError ? error.message : String(error)
      toast(`${context}: ${message}`, 'error')
    }
  }, [toast])

  const refreshSettings = useCallback(async () => { setSettings(await api.settings()) }, [])
  const refreshModels = useCallback(async () => {
    const data = await api.models()
    setModels(data.models); setRuntime(data.runtime)
  }, [])
  const refreshProjects = useCallback(async () => { setProjects((await api.projects()).projects) }, [])
  const refreshConversations = useCallback(async () => {
    setConversations((await api.conversations()).conversations)
  }, [])
  const refreshMemories = useCallback(async () => { setMemories((await api.memories()).memories) }, [])
  const refreshDocuments = useCallback(async () => { setDocuments((await api.documents()).documents) }, [])

  // ---- boot -----------------------------------------------------------
  useEffect(() => {
    let cancelled = false
    const boot = async () => {
      try {
        await api.health()
        if (cancelled) return
        await Promise.all([
          refreshSettings(), refreshModels(), refreshProjects(),
          refreshConversations(), refreshMemories(), refreshDocuments(),
        ])
        if (!cancelled) { setReady(true); setBootError(null) }
      } catch (error) {
        if (!cancelled) {
          setBootError(error instanceof ApiError ? error.message : String(error))
          window.setTimeout(boot, 1500)   // the sidecar may still be starting
        }
      }
    }
    boot()
    return () => { cancelled = true }
  }, [refreshSettings, refreshModels, refreshProjects, refreshConversations, refreshMemories, refreshDocuments])

  // Streaming lives outside React, so its side effects are wired up once here
  // rather than from whichever view happens to be mounted.
  useEffect(() => {
    configureStreams({
      onConversationsChanged: () => { void refreshConversations() },
      onMemoriesChanged: () => { void refreshMemories() },
      onToast: (message, tone) => toast(message, tone),
    })
  }, [refreshConversations, refreshMemories, toast])

  useEffect(() => {
    if (!ready || !activeConversationId) return
    if (!conversations.some((item) => item.id === activeConversationId)) {
      remember('aster.conversation', null)
      setActiveConversationId(null)
    }
  }, [ready, conversations, activeConversationId])

  // ---- appearance -----------------------------------------------------
  useEffect(() => {
    if (!settings) return
    const { theme, accent, font_scale, reduce_motion } = settings.appearance
    const root = document.documentElement
    const apply = () => {
      const resolved = theme === 'system'
        ? (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark')
        : theme
      root.dataset.theme = resolved
    }
    apply()
    root.dataset.accent = accent
    root.dataset.reduceMotion = String(reduce_motion)
    root.style.fontSize = `${16 * (font_scale || 1)}px`
    const media = window.matchMedia('(prefers-color-scheme: light)')
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [settings])

  const saveSettings = useCallback(async (section: string, patch: Record<string, unknown>) => {
    await guard(async () => {
      await api.updateSettings(section, patch)
      await refreshSettings()
    }, 'Could not save settings')
  }, [guard, refreshSettings])

  const loadModel = useCallback(async (id: string) => {
    setRuntime((current) => ({ ...(current ?? { model_id: null, info: null, error: null, loaded_at: null }), loading: true }))
    await guard(async () => {
      await api.loadModel(id)
      await refreshModels()
    }, 'Could not load model')
    await refreshModels()
  }, [guard, refreshModels])

  const remember = (key: string, value: string | null) => {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
  }
  const setView = useCallback((next: View) => {
    remember('aster.view', next)
    setViewState(next)
  }, [])
  const openConversation = useCallback((id: string | null) => {
    remember('aster.conversation', id)
    setActiveConversationId(id)
  }, [])
  const openProject = useCallback((id: string | null) => {
    remember('aster.project', id)
    setActiveProjectId(id)
  }, [])

  const newChat = useCallback(async (projectId?: string | null) => {
    try {
      const conversation = await api.createConversation({
        project_id: projectId ?? null,
        thinking: settings?.generation.default_thinking ?? false,
      })
      await refreshConversations()
      openConversation(conversation.id)
      setView(projectId ? 'projects' : 'chats')
      return conversation
    } catch (error) {
      toast(error instanceof ApiError ? error.message : String(error), 'error')
      return null
    }
  }, [refreshConversations, settings, toast, openConversation, setView])


  const value = useMemo<Store>(() => ({
    ready, bootError, settings, models, runtime, projects, conversations, memories, documents,
    view, activeConversationId, activeProjectId, toasts,
    setView, openConversation, openProject, toast, dismissToast,
    refreshSettings, refreshModels, refreshProjects, refreshConversations, refreshMemories, refreshDocuments,
    saveSettings, loadModel, newChat,
  }), [
    ready, bootError, settings, models, runtime, projects, conversations, memories, documents,
    view, activeConversationId, activeProjectId, toasts,
    setView, openConversation, openProject, toast, dismissToast,
    refreshSettings, refreshModels, refreshProjects, refreshConversations, refreshMemories, refreshDocuments,
    saveSettings, loadModel, newChat,
  ])

  return <StoreContext.Provider value={value}>{children}</StoreContext.Provider>
}
