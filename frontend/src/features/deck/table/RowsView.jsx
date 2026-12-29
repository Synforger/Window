// The rows of a page as the page's view says: a table, the kanban, the gantt or "Running". `scope` is the page (a book or every book, and the row the rows stand under), `view` the choices of the page.
// The first three stand in the scope; what runs is one, whatever the page. The table has the panel of picking rows to run at the foot of the view.

import GanttView from '../GanttView.jsx'
import KanbanView from '../KanbanView.jsx'
import RunPanel from '../run/RunPanel.jsx'
import RunView from '../run/RunView.jsx'
import TableView from './TableView.jsx'
import { EVERY_BOOK, GANTT, KANBAN, RUN } from './viewShape.js'

/** @param {{ scope?: { book: string | null, rootId: number | null }, view: { kind: string } & ReturnType<typeof import('./viewShape.js').readTableView> }} props */
export default function RowsView({ scope = EVERY_BOOK, view }) {
  if (view.kind === KANBAN) return <KanbanView scope={scope} />
  if (view.kind === GANTT) return <GanttView scope={scope} view={view} />
  if (view.kind === RUN) return <RunView />
  return (
    <>
      <TableView scope={scope} view={view} />
      <RunPanel />
    </>
  )
}
