import { Building2, PlusCircle } from 'lucide-react'
import { useWorkspace } from '../../context/WorkspaceContext'
import EmptyState from './EmptyState'
import ErrorState from './ErrorState'
import LoadingSkeleton from './LoadingSkeleton'

export default function NoWorkspaceState({ moduleName = 'this module', title, description }) {
  const { loading, error, refreshWorkspaces, openCreateWorkspaceModal } = useWorkspace()

  if (loading) {
    return <LoadingSkeleton variant="cards" count={3} />
  }

  if (error) {
    return (
      <ErrorState
        title="Unable to load workspaces"
        message={error}
        onRetry={() => refreshWorkspaces()}
      />
    )
  }

  return (
    <EmptyState
      icon={Building2}
      title={title || 'No Active Workspace Selected'}
      description={
        description ||
        `Create or select a company workspace to access ${moduleName}. New accounts start isolated with zero automatic demo access.`
      }
      action={
        <button type="button" onClick={openCreateWorkspaceModal} className="vs-btn-primary">
          <PlusCircle className="h-4 w-4" />
          Create Company Workspace
        </button>
      }
    />
  )
}
