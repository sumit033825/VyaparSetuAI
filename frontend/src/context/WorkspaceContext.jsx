import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { createWorkspace, fetchWorkspaces } from '../api/client'
import { useAuth } from './AuthContext'

const WorkspaceContext = createContext(null)
const STORAGE_KEY = 'vyaparsetu_active_workspace_id'

function formatWsError(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail
  if (detail && typeof detail === 'object' && detail.message) return detail.message
  if (err?.message) return err.message
  return 'Failed to load workspaces.'
}

export function WorkspaceProvider({ children }) {
  const { isAuthenticated, emailVerified, loading: authLoading } = useAuth()
  const [workspaces, setWorkspaces] = useState([])
  const [activeWorkspace, setActiveWorkspace] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [createModalOpen, setCreateModalOpen] = useState(false)

  const refreshWorkspaces = useCallback(async (preferredId = null) => {
    if (authLoading) {
      return []
    }
    if (!isAuthenticated || !emailVerified) {
      setWorkspaces([])
      setActiveWorkspace(null)
      setError(null)
      setLoading(false)
      return []
    }
    setLoading(true)
    setError(null)
    let lastErr = null
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const res = await fetchWorkspaces()
        const list = res?.items || []
        setWorkspaces(list)
        const savedId = preferredId || localStorage.getItem(STORAGE_KEY)
        const matched = list.find((w) => w.id === savedId) || list[0] || null
        setActiveWorkspace(matched)
        if (matched) {
          localStorage.setItem(STORAGE_KEY, matched.id)
        } else {
          localStorage.removeItem(STORAGE_KEY)
        }
        setLoading(false)
        return list
      } catch (err) {
        lastErr = err
        const statusCode = err?.response?.status
        if (attempt === 0 && (!statusCode || statusCode >= 500)) {
          await new Promise((r) => setTimeout(r, 600))
          continue
        }
        break
      }
    }
    setError(formatWsError(lastErr))
    setLoading(false)
    return []
  }, [authLoading, isAuthenticated, emailVerified])

  useEffect(() => {
    refreshWorkspaces()
  }, [refreshWorkspaces])

  function selectWorkspace(workspaceId) {
    const found = workspaces.find((w) => w.id === workspaceId)
    if (found) {
      setActiveWorkspace(found)
      localStorage.setItem(STORAGE_KEY, found.id)
    }
  }

  async function handleCreateWorkspace(name, gstin, description) {
    const payload = { name: name.trim() }
    if (gstin && gstin.trim()) payload.gstin = gstin.trim().toUpperCase()
    if (description && description.trim()) payload.description = description.trim()
    const created = await createWorkspace(payload)
    localStorage.setItem(STORAGE_KEY, created.id)
    await refreshWorkspaces(created.id)
    setActiveWorkspace(created)
    return created
  }

  return (
    <WorkspaceContext.Provider
      value={{
        workspaces,
        activeWorkspace,
        activeWorkspaceId: activeWorkspace?.id || null,
        loading,
        error,
        createModalOpen,
        openCreateWorkspaceModal: () => setCreateModalOpen(true),
        closeCreateWorkspaceModal: () => setCreateModalOpen(false),
        selectWorkspace,
        createWorkspace: handleCreateWorkspace,
        refreshWorkspaces,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  )
}

export function useWorkspace() {
  const ctx = useContext(WorkspaceContext)
  if (!ctx) {
    throw new Error('useWorkspace must be used inside WorkspaceProvider')
  }
  return ctx
}
