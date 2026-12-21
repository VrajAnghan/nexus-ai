"""Workflow Automation service package."""

from app.services.workflow_automation.service import (
    create_task,
    create_template,
    delete_task,
    generate_tasks_ai_summary,
    handle_workflow_event,
    list_runs,
    list_tasks,
    list_templates,
    update_task,
    update_template,
)

__all__ = [
    "create_task",
    "create_template",
    "delete_task",
    "generate_tasks_ai_summary",
    "handle_workflow_event",
    "list_runs",
    "list_tasks",
    "list_templates",
    "update_task",
    "update_template",
]
