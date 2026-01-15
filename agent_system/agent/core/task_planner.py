"""
Task Planner - Decompose Complex Requests into Executable Workflows

This module:
1. Analyzes user intent and entities
2. Decomposes complex multi-step requests
3. Creates execution plans with dependencies
4. Optimizes workflow execution order
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
from loguru import logger

try:
    from .intent_classifier import Intent
except ImportError:
    from intent_classifier import Intent


class TaskType(Enum):
    """Types of executable tasks."""
    RAG_QUERY = "rag_query"
    GENERATE_LO = "generate_lo"
    GENERATE_MODULE = "generate_module"
    GENERATE_QUIZ = "generate_quiz"
    UPDATE_KNOWLEDGE = "update_knowledge"
    CREATE_DOCUMENT = "create_document"
    SEND_EMAIL = "send_email"


@dataclass
class Task:
    """Represents a single executable task."""
    task_id: str
    task_type: TaskType
    description: str
    parameters: Dict[str, Any]
    dependencies: List[str] = field(default_factory=list)
    priority: int = 0
    estimated_duration_seconds: Optional[int] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert task to dictionary."""
        return {
            "task_id": self.task_id,
            "task_type": self.task_type.value,
            "description": self.description,
            "parameters": self.parameters,
            "dependencies": self.dependencies,
            "priority": self.priority,
            "estimated_duration_seconds": self.estimated_duration_seconds
        }


@dataclass
class ExecutionPlan:
    """Represents a complete execution plan."""
    plan_id: str
    user_input: str
    intent: Intent
    tasks: List[Task]
    is_multi_step: bool
    total_estimated_duration_seconds: Optional[int] = None
    metadata: Optional[Dict[str, Any]] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert execution plan to dictionary."""
        return {
            "plan_id": self.plan_id,
            "user_input": self.user_input,
            "intent": self.intent.value,
            "tasks": [task.to_dict() for task in self.tasks],
            "is_multi_step": self.is_multi_step,
            "total_estimated_duration_seconds": self.total_estimated_duration_seconds,
            "metadata": self.metadata or {}
        }


class TaskPlanner:
    """Plans and decomposes tasks for execution."""
    
    # Task duration estimates (seconds)
    TASK_DURATIONS = {
        TaskType.RAG_QUERY: 5,
        TaskType.GENERATE_LO: 30,
        TaskType.GENERATE_MODULE: 120,
        TaskType.GENERATE_QUIZ: 60,
        TaskType.UPDATE_KNOWLEDGE: 300,
        TaskType.CREATE_DOCUMENT: 10,
        TaskType.SEND_EMAIL: 5,
    }
    
    def __init__(self):
        """Initialize TaskPlanner."""
        self.task_counter = 0
        self.plan_counter = 0
        logger.info("TaskPlanner initialized")
    
    def create_plan(
        self,
        user_input: str,
        intent: Intent,
        entities: Dict[str, Any],
        is_multi_step: bool = False
    ) -> ExecutionPlan:
        """
        Create an execution plan from user intent and entities.
        
        Args:
            user_input: User's natural language input
            intent: Classified intent
            entities: Extracted entities from input
            is_multi_step: Whether this is a multi-step workflow
        
        Returns:
            ExecutionPlan object
        """
        self.plan_counter += 1
        plan_id = f"plan_{self.plan_counter:04d}"
        
        # Create tasks based on intent
        tasks = self._create_tasks_for_intent(intent, entities, user_input)
        
        # Calculate total estimated duration
        total_duration = sum(
            task.estimated_duration_seconds or 0
            for task in tasks
        )
        
        plan = ExecutionPlan(
            plan_id=plan_id,
            user_input=user_input,
            intent=intent,
            tasks=tasks,
            is_multi_step=is_multi_step or len(tasks) > 1,
            total_estimated_duration_seconds=total_duration if total_duration > 0 else None,
            metadata={"entities": entities}
        )
        
        logger.info(f"Created plan {plan_id} with {len(tasks)} tasks")
        return plan
    
    def _create_tasks_for_intent(
        self,
        intent: Intent,
        entities: Dict[str, Any],
        user_input: str
    ) -> List[Task]:
        """
        Create tasks based on intent.
        
        Args:
            intent: User intent
            entities: Extracted entities
            user_input: Original user input
        
        Returns:
            List of Task objects
        """
        tasks = []
        
        if intent == Intent.QUESTION:
            # Simple RAG query
            tasks.append(self._create_rag_task(user_input, entities))
        
        elif intent == Intent.EXPLAIN:
            # Detailed explanation - generate LOs then Module
            lo_task = self._create_lo_generation_task(entities)
            tasks.append(lo_task)
            
            module_task = self._create_module_generation_task(entities)
            module_task.dependencies = [lo_task.task_id]
            tasks.append(module_task)
        
        elif intent == Intent.GENERATE_LO:
            # Generate learning objectives
            tasks.append(self._create_lo_generation_task(entities))
        
        elif intent == Intent.GENERATE_MODULE:
            # Generate module - might need LOs first
            if not entities.get("has_existing_los"):
                # First generate LOs, then module
                lo_task = self._create_lo_generation_task(entities)
                tasks.append(lo_task)
                
                module_task = self._create_module_generation_task(entities)
                module_task.dependencies = [lo_task.task_id]
                tasks.append(module_task)
            else:
                # Just generate module
                tasks.append(self._create_module_generation_task(entities))
        
        elif intent == Intent.GENERATE_QUIZ:
            # Generate quiz
            tasks.append(self._create_quiz_generation_task(entities))
        
        elif intent == Intent.UPDATE_KNOWLEDGE:
            # Update knowledge base
            tasks.append(self._create_knowledge_update_task(entities))
        
        elif intent == Intent.COMPLEX_WORKFLOW:
            # Decompose complex workflow
            tasks = self._decompose_complex_workflow(user_input, entities)
        
        else:
            # Unclear intent - default to RAG query
            logger.warning(f"Unclear intent, defaulting to RAG query")
            tasks.append(self._create_rag_task(user_input, entities))
        
        return tasks
    
    def _create_rag_task(self, query: str, entities: Dict[str, Any]) -> Task:
        """Create a RAG query task."""
        self.task_counter += 1
        
        parameters = {
            "query": query,
            "course_id": entities.get("course_id"),
            "top_k": entities.get("top_k", 5)
        }
        
        # Add persona context if available
        if "persona_context" in entities:
            parameters["persona_context"] = entities["persona_context"]
        
        return Task(
            task_id=f"task_{self.task_counter:04d}",
            task_type=TaskType.RAG_QUERY,
            description=f"Answer question: {query[:50]}...",
            parameters=parameters,
            estimated_duration_seconds=self.TASK_DURATIONS[TaskType.RAG_QUERY]
        )
    
    def _create_lo_generation_task(self, entities: Dict[str, Any]) -> Task:
        """Create a learning objectives generation task."""
        self.task_counter += 1
        topic = entities.get("topic", "Unknown Topic")
        n_los = entities.get("numbers", [6])[0] if entities.get("numbers") else 6
        
        return Task(
            task_id=f"task_{self.task_counter:04d}",
            task_type=TaskType.GENERATE_LO,
            description=f"Generate {n_los} learning objectives for: {topic}",
            parameters={
                "topic": topic,
                "n_los": n_los,
                "course_id": entities.get("course_id")
            },
            estimated_duration_seconds=self.TASK_DURATIONS[TaskType.GENERATE_LO]
        )
    
    def _create_module_generation_task(self, entities: Dict[str, Any]) -> Task:
        """Create a module generation task."""
        self.task_counter += 1
        topic = entities.get("topic", "Unknown Topic")
        
        # Check if email is requested
        email_address = entities.get("email")
        send_email = email_address is not None
        export_pdf = send_email or entities.get("export_pdf", False)
        
        parameters = {
            "topic": topic,
            "learning_objectives": entities.get("learning_objectives"),
            "course_id": entities.get("course_id"),
            "user_preferences": entities.get("user_preferences", {}),
            "export_pdf": export_pdf
        }
        
        # Add email parameters if email is requested
        if send_email:
            parameters["send_email"] = True
            parameters["email_address"] = email_address
        
        return Task(
            task_id=f"task_{self.task_counter:04d}",
            task_type=TaskType.GENERATE_MODULE,
            description=f"Generate module content for: {topic}",
            parameters=parameters,
            estimated_duration_seconds=self.TASK_DURATIONS[TaskType.GENERATE_MODULE]
        )
    
    def _create_quiz_generation_task(self, entities: Dict[str, Any]) -> Task:
        """Create a quiz generation task."""
        self.task_counter += 1
        topic = entities.get("topic", "Unknown Topic")
        
        # Check if email is requested
        email_address = entities.get("email")
        send_email = email_address is not None
        export_pdf = send_email or entities.get("export_pdf", False)
        
        parameters = {
            "topic": topic,
            "module_content": entities.get("module_content"),
            "course_id": entities.get("course_id"),
            "num_questions": entities.get("numbers", [10])[0] if entities.get("numbers") else 10,
            "export_pdf": export_pdf
        }
        
        # Add email parameters if email is requested
        if send_email:
            parameters["send_email"] = True
            parameters["email_address"] = email_address
        
        return Task(
            task_id=f"task_{self.task_counter:04d}",
            task_type=TaskType.GENERATE_QUIZ,
            description=f"Generate quiz for: {topic}",
            parameters=parameters,
            estimated_duration_seconds=self.TASK_DURATIONS[TaskType.GENERATE_QUIZ]
        )
    
    def _create_knowledge_update_task(self, entities: Dict[str, Any]) -> Task:
        """Create a knowledge base update task."""
        self.task_counter += 1
        
        return Task(
            task_id=f"task_{self.task_counter:04d}",
            task_type=TaskType.UPDATE_KNOWLEDGE,
            description="Update knowledge base with latest information",
            parameters={
                "sources": entities.get("sources", ["ai_news"]),
                "force_refresh": entities.get("force_refresh", False)
            },
            estimated_duration_seconds=self.TASK_DURATIONS[TaskType.UPDATE_KNOWLEDGE]
        )
    
    def _decompose_complex_workflow(
        self,
        user_input: str,
        entities: Dict[str, Any]
    ) -> List[Task]:
        """
        Decompose a complex multi-step workflow.
        
        Args:
            user_input: User input text
            entities: Extracted entities
        
        Returns:
            List of tasks with dependencies
        """
        tasks = []
        
        # Example: "Create LOs for Python, then generate module, then create quiz"
        # Pattern detection for common workflows
        
        # Workflow 1: LO → Module
        if "learning objectives" in user_input.lower() and "module" in user_input.lower():
            lo_task = self._create_lo_generation_task(entities)
            tasks.append(lo_task)
            
            module_task = self._create_module_generation_task(entities)
            module_task.dependencies = [lo_task.task_id]
            tasks.append(module_task)
        
        # Workflow 2: Module → Quiz
        if "module" in user_input.lower() and "quiz" in user_input.lower():
            if not tasks:  # No module task yet
                module_task = self._create_module_generation_task(entities)
                tasks.append(module_task)
            else:
                module_task = tasks[-1]  # Use last task
            
            quiz_task = self._create_quiz_generation_task(entities)
            quiz_task.dependencies = [module_task.task_id]
            tasks.append(quiz_task)
        
        # Workflow 3: LO → Module → Quiz (complete pipeline)
        if "learning objectives" in user_input.lower() and "module" in user_input.lower() and "quiz" in user_input.lower():
            # Already handled by workflows 1 and 2 above
            pass
        
        # If no specific workflow detected, fallback to sequential tasks
        if not tasks:
            logger.warning("Could not decompose complex workflow, creating default tasks")
            tasks.append(self._create_rag_task(user_input, entities))
        
        return tasks
    
    def get_execution_order(self, plan: ExecutionPlan) -> List[Task]:
        """
        Get tasks in optimal execution order respecting dependencies.
        
        Args:
            plan: Execution plan
        
        Returns:
            List of tasks in execution order
        """
        # Build dependency graph
        task_map = {task.task_id: task for task in plan.tasks}
        executed = set()
        execution_order = []
        
        # Debug: Log all tasks and their dependencies
        logger.debug("=== Dependency Analysis ===")
        for task in plan.tasks:
            logger.debug(f"  {task.task_id} ({task.task_type.value}): depends on {task.dependencies}")
        
        def can_execute(task: Task) -> bool:
            """Check if all dependencies are satisfied."""
            can_run = all(dep in executed for dep in task.dependencies)
            if not can_run and task.dependencies:
                missing = [dep for dep in task.dependencies if dep not in executed]
                logger.debug(f"  {task.task_id} blocked by: {missing}")
            return can_run
        
        # Topological sort
        while len(executed) < len(plan.tasks):
            # Find tasks that can be executed
            ready_tasks = [
                task for task in plan.tasks
                if task.task_id not in executed and can_execute(task)
            ]
            
            if not ready_tasks:
                logger.error("Circular dependency detected or invalid plan")
                break
            
            # Sort by priority (higher first)
            ready_tasks.sort(key=lambda t: t.priority, reverse=True)
            
            # Execute highest priority task
            next_task = ready_tasks[0]
            execution_order.append(next_task)
            executed.add(next_task.task_id)
        
        return execution_order
    
    def get_parallel_tasks(self, plan: ExecutionPlan) -> List[List[Task]]:
        """
        Group tasks that can be executed in parallel.
        
        Args:
            plan: Execution plan
        
        Returns:
            List of task groups (each group can run in parallel)
        """
        task_map = {task.task_id: task for task in plan.tasks}
        executed = set()
        parallel_groups = []
        
        def can_execute(task: Task) -> bool:
            """Check if all dependencies are satisfied."""
            return all(dep in executed for dep in task.dependencies)
        
        while len(executed) < len(plan.tasks):
            # Find all tasks that can execute now
            ready_tasks = [
                task for task in plan.tasks
                if task.task_id not in executed and can_execute(task)
            ]
            
            if not ready_tasks:
                break
            
            # All ready tasks can execute in parallel
            parallel_groups.append(ready_tasks)
            executed.update(task.task_id for task in ready_tasks)
        
        return parallel_groups


# Example usage and testing
if __name__ == "__main__":
    from .intent_classifier import IntentClassifier
    
    planner = TaskPlanner()
    classifier = IntentClassifier()
    
    # Test cases
    test_inputs = [
        "What is machine learning?",
        "Create 5 learning objectives for Python programming",
        "Generate a module on neural networks with 7 LOs",
        "Create LOs for databases, then generate module content, then make a quiz",
    ]
    
    print("\n=== Task Planning Tests ===\n")
    for test_input in test_inputs:
        intent, confidence, metadata = classifier.classify(test_input)
        entities = metadata.get("entities", {})
        is_multi_step = classifier.is_multi_step(test_input)
        
        # Create plan
        plan = planner.create_plan(test_input, intent, entities, is_multi_step)
        
        print(f"Input: {test_input}")
        print(f"Intent: {intent.value} (confidence={confidence:.2f})")
        print(f"Plan ID: {plan.plan_id}")
        print(f"Tasks: {len(plan.tasks)}")
        print(f"Estimated Duration: {plan.total_estimated_duration_seconds}s")
        
        # Show execution order
        execution_order = planner.get_execution_order(plan)
        print(f"\nExecution Order:")
        for i, task in enumerate(execution_order, 1):
            deps = f" (depends on: {', '.join(task.dependencies)})" if task.dependencies else ""
            print(f"  {i}. [{task.task_type.value}] {task.description}{deps}")
        
        print("\n" + "="*80 + "\n")
