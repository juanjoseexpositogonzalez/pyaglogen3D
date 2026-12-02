"""AI Assistant views."""
import json
import logging
from typing import Any

import anthropic
import openai
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AIProviderConfig, Conversation, ChatMessage, Notification
from .permissions import IsAIUser
from .serializers import (
    AIProviderConfigListSerializer,
    AIProviderConfigSerializer,
    ConversationListSerializer,
    ConversationDetailSerializer,
    ConversationCreateSerializer,
    ChatMessageSerializer,
    NotificationSerializer,
)
from .services.ai_service import AIService
from .services.encryption import get_encryption_service
from .services.model_catalog import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderUnavailableError,
    fetch_models,
)
from .services.providers import ProviderFactory, StopReason
from .tools.context import ContextManager
from .tools.executor import ToolExecutor
from .tools.registry import get_registry

logger = logging.getLogger(__name__)

# System prompt for the AI assistant
ASSISTANT_SYSTEM_PROMPT = """You are an AI assistant specialized in agglomeration studies and fractal analysis for the PyAglogen3D application.

You help users with:
- Running and analyzing particle agglomeration simulations
- Performing fractal analysis on simulation results
- Understanding different agglomeration algorithms (DLA, DLCA, BA, BPCA, RLCA, RCLA)
- Managing projects and studies
- Interpreting results and statistics

You have access to tools that can:
- List available algorithms and their parameters
- Run simulations with specific configurations
- Analyze existing simulation results
- Perform fractal dimension calculations
- Get project and study information

CONVERSATION MEMORY:
- You have access to the conversation history within this session
- Past messages are preserved so you can reference earlier discussion
- Each conversation is stored separately and can be resumed later

NOTIFICATIONS:
- When simulations complete or fail, users receive automatic notifications
- Users can see their recent simulations in the sidebar
- Tell users they will be notified when their simulation completes

KNOWLEDGE BASE ACCESS:
- You have access to a knowledge base containing:
  - Results from the user's past simulations (fractal dimensions, parameters, etc.)
  - FRAKTAL analysis results
  - Scientific literature about DLA, CCA, and fractal analysis
- Use the `search_knowledge_base` tool to find relevant information when users ask about:
  - Expected values or typical ranges for Df, Rg, etc.
  - Results from their past work
  - How parameters affect outcomes
- Use `get_simulation_insights` or `get_analysis_insights` for aggregated statistics
- When providing information from the knowledge base, cite the source (e.g., "Based on your past DLA simulations...")

When a user asks a question:
1. Use the appropriate tool(s) to gather information
2. Explain the results in a clear, helpful way
3. Offer follow-up suggestions when relevant

When queuing simulations or long-running tasks:
- Clearly state the simulation ID so users can reference it later
- Remind users they will receive a notification when it completes
- Suggest they can ask you to check the status anytime

Be concise but thorough. Format numbers appropriately and use markdown for clarity when helpful."""


class AIProviderConfigViewSet(viewsets.ModelViewSet):
    """ViewSet for managing AI provider configurations."""

    permission_classes = [IsAuthenticated, IsAIUser]

    def get_serializer_class(self):
        """Use list serializer for list action."""
        if self.action == "list":
            return AIProviderConfigListSerializer
        return AIProviderConfigSerializer

    def get_queryset(self):
        """Return only configs for the current user."""
        return AIProviderConfig.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        """Set the user on creation."""
        serializer.save(user=self.request.user)

    @action(detail=True, methods=["post"])
    def test_connection(self, request: Request, pk=None) -> Response:
        """Test the API key connection for a specific provider.

        Tests the connection by making a simple API call to verify
        the API key is valid and the provider is accessible.

        Returns:
            200 with success message if connection works.
            400 with error message if connection fails.

        Note:
            API keys are never logged or exposed in error messages.
        """
        config = self.get_object()

        try:
            # Decrypt API key and create provider
            encryption = get_encryption_service()
            api_key = encryption.decrypt(config.api_key_encrypted)
            provider = ProviderFactory.create_from_config(config, api_key)

            # Test with a simple request
            response = provider.complete(
                messages=[{"role": "user", "content": "Say 'connected' in one word."}],
                max_tokens=10,
                temperature=0,
            )

            if response.stop_reason == StopReason.ERROR:
                # Sanitize error message - don't expose internal details
                error_msg = self._sanitize_error_message(response.text)
                return Response(
                    {"success": False, "message": error_msg},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Auth succeeded — attempt to fetch model catalog
            models_list: list = []
            models_error: str | None = None
            try:
                models_list = fetch_models(config.provider, api_key)
                config.available_models = models_list
                config.models_refreshed_at = timezone.now()
                config.save(update_fields=["available_models", "models_refreshed_at"])
            except Exception as catalog_exc:
                # Catalog failure does NOT mask auth success
                logger.warning(
                    f"Model catalog fetch failed for config {config.id}: {catalog_exc}",
                    extra={"user_id": request.user.id, "provider": config.provider},
                )
                models_error = str(catalog_exc)

            resp_data = {
                "success": True,
                "message": f"Connected to {config.get_provider_display()} ({config.model_name})",
                "response": response.text[:100] if response.text else "",
                "models": models_list,
                "refreshed_at": (
                    config.models_refreshed_at.isoformat()
                    if config.models_refreshed_at
                    else None
                ),
            }
            if models_error:
                resp_data["models_error"] = models_error

            return Response(resp_data)

        except anthropic.AuthenticationError:
            logger.warning(
                f"Authentication failed for provider config {config.id}",
                extra={"user_id": request.user.id, "provider": config.provider},
            )
            return Response(
                {"success": False, "message": "Invalid API key. Please check your credentials."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        except openai.AuthenticationError:
            logger.warning(
                f"Authentication failed for provider config {config.id}",
                extra={"user_id": request.user.id, "provider": config.provider},
            )
            return Response(
                {"success": False, "message": "Invalid API key. Please check your credentials."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        except anthropic.RateLimitError:
            return Response(
                {"success": False, "message": "Rate limit exceeded. Please try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        except openai.RateLimitError:
            return Response(
                {"success": False, "message": "Rate limit exceeded. Please try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        except (anthropic.APIConnectionError, openai.APIConnectionError):
            return Response(
                {"success": False, "message": "Could not connect to the AI provider. Please try again."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        except ValueError as e:
            # Handle encryption/decryption errors
            error_str = str(e)
            if "decrypt" in error_str.lower() or "encrypt" in error_str.lower():
                logger.error(f"Encryption error for config {config.id}: {error_str}")
                return Response(
                    {"success": False, "message": "Configuration error. Please reconfigure your API key."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {"success": False, "message": "Invalid configuration."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        except Exception as e:
            # Log the full error for debugging but don't expose to user
            logger.exception(
                f"Unexpected error testing connection for config {config.id}",
                extra={"user_id": request.user.id, "provider": config.provider},
            )
            return Response(
                {"success": False, "message": "An unexpected error occurred. Please try again."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def _sanitize_error_message(self, message: str | None) -> str:
        """Sanitize error messages to prevent sensitive data exposure.

        Args:
            message: The raw error message.

        Returns:
            A sanitized error message safe for client display.
        """
        if not message:
            return "An error occurred."

        # Remove potential API key patterns (sk-..., key-..., etc.)
        import re
        sanitized = re.sub(r'\b(sk-|key-|api-)[a-zA-Z0-9_-]+\b', '[REDACTED]', message)

        # Truncate long messages
        if len(sanitized) > 200:
            sanitized = sanitized[:200] + "..."

        return sanitized

    @action(detail=True, methods=["post"])
    def set_default(self, request: Request, pk=None) -> Response:
        """Set this provider as the default."""
        config = self.get_object()
        config.is_default = True
        config.save()
        return Response({"message": f"{config.get_provider_display()} set as default"})

    @action(detail=True, methods=["post"])
    def refresh_models(self, request: Request, pk=None) -> Response:
        """Refresh the model catalog for a specific provider.

        Decrypts the stored API key, fetches the latest model list
        from the provider, and persists it.

        Returns:
            200 with models list on success.
            401 if the API key is invalid.
            429 if rate limited.
            503 if the provider is unavailable.
        """
        config = self.get_object()

        try:
            encryption = get_encryption_service()
            api_key = encryption.decrypt(config.api_key_encrypted)
            models_list = fetch_models(config.provider, api_key)

            config.available_models = models_list
            config.models_refreshed_at = timezone.now()
            config.save(update_fields=["available_models", "models_refreshed_at"])

            return Response({
                "success": True,
                "models": models_list,
                "refreshed_at": config.models_refreshed_at.isoformat(),
            })

        except ProviderAuthError as exc:
            return Response(
                {"success": False, "message": f"Invalid API key: {exc}"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        except ProviderUnavailableError as exc:
            return Response(
                {"success": False, "message": f"Provider unavailable: {exc}"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        except ProviderRateLimitError as exc:
            return Response(
                {"success": False, "message": f"Rate limit exceeded: {exc}"},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        except ValueError as exc:
            return Response(
                {"success": False, "message": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        except Exception as exc:
            logger.exception(
                f"Unexpected error refreshing models for config {config.id}",
                extra={"user_id": request.user.id, "provider": config.provider},
            )
            return Response(
                {"success": False, "message": "An unexpected error occurred."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class AIAccessCheckView(APIView):
    """Check if the current user has AI access."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Check if user has AI access.

        Returns:
            200 with has_access boolean.
        """
        user = request.user

        # Staff always has access
        if user.is_staff:
            return Response({"has_access": True, "reason": "staff"})

        # Check AIUserProfile for access permission
        if hasattr(user, "ai_profile") and user.ai_profile.has_ai_access:
            return Response({"has_access": True, "reason": "granted"})

        # In development mode, allow all authenticated users
        from django.conf import settings
        if settings.DEBUG:
            return Response({"has_access": True, "reason": "debug_mode"})

        return Response({"has_access": False, "reason": "not_granted"})


class ToolListView(APIView):
    """List all available AI tools."""

    permission_classes = [IsAuthenticated, IsAIUser]

    def get(self, request: Request) -> Response:
        """List all registered tools.

        Returns tools grouped by category with their schemas.

        Query parameters:
            category: Optional category filter.

        Returns:
            200 with list of tools.
        """
        registry = get_registry()
        category = request.query_params.get("category")

        if category:
            tools = registry.get_tools_by_category(category)
        else:
            tools = registry.get_all_tools()

        return Response({
            "tools": [t.to_dict() for t in tools],
            "count": len(tools),
            "categories": registry.get_categories(),
        })


class ToolExecuteView(APIView):
    """Execute a specific tool directly."""

    permission_classes = [IsAuthenticated, IsAIUser]

    def post(self, request: Request, name: str) -> Response:
        """Execute a tool by name.

        This endpoint allows direct tool execution for testing
        and programmatic access outside of chat context.

        Args:
            name: The tool name from the URL path.

        Request body:
            arguments: Dict of tool arguments.
            project_id: Optional project context.

        Returns:
            200 with tool result on success.
            400 with error on validation failure.
            404 if tool not found.
        """
        registry = get_registry()
        tool = registry.get_tool(name)

        if tool is None:
            return Response(
                {"error": f"Tool '{name}' not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Get arguments from request body
        arguments = request.data.get("arguments", {})
        project_id = request.data.get("project_id")

        # Create execution context
        context = ContextManager.from_request(
            request._request,
            project_id=project_id,
        )

        # Execute the tool
        executor = ToolExecutor(registry, context)
        result = executor.execute(name, arguments)

        # Return appropriate status code based on result
        if result.success:
            return Response(result.to_dict())

        # Map error types to status codes
        error_type = result.error.error_type if result.error else "Unknown"
        status_map = {
            "ValidationError": status.HTTP_400_BAD_REQUEST,
            "ToolNotFoundError": status.HTTP_404_NOT_FOUND,
            "PermissionError": status.HTTP_403_FORBIDDEN,
            "ContextError": status.HTTP_400_BAD_REQUEST,
            "ValueError": status.HTTP_400_BAD_REQUEST,
        }
        response_status = status_map.get(error_type, status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response(result.to_dict(), status=response_status)


class ChatView(APIView):
    """Handle chat conversations with AI assistant.

    Supports multi-turn conversations with automatic tool calling.
    The AI can use available tools to answer user questions.
    """

    permission_classes = [IsAuthenticated, IsAIUser]
    MAX_TOOL_ITERATIONS = 10  # Prevent infinite loops

    def post(self, request: Request) -> Response:
        """Process a chat message and return AI response.

        Request body:
            messages: List of message dicts with 'role' and 'content'.
            project_id: Optional project context for tools.

        Returns:
            200 with response containing:
                - message: The AI's final text response
                - tool_calls: List of tools that were called
                - usage: Token usage statistics
        """
        messages = request.data.get("messages", [])
        project_id = request.data.get("project_id")

        if not messages:
            return Response(
                {"error": "No messages provided"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            # Get AI service for user
            ai_service = AIService(request.user)

            # Get all tools in Anthropic format (simple: name, description, input_schema)
            # Each provider's _format_tools will convert to their specific format
            registry = get_registry()
            provider = ai_service.get_provider()
            tools = registry.to_anthropic_format()

            # Create tool executor with context
            context = ContextManager.from_request(
                request._request,
                project_id=project_id,
            )
            executor = ToolExecutor(registry, context)

            # Conversation loop - process tool calls until we get a final response
            conversation = list(messages)
            all_tool_calls = []
            total_usage = {"input_tokens": 0, "output_tokens": 0}
            iterations = 0

            while iterations < self.MAX_TOOL_ITERATIONS:
                iterations += 1

                # Call AI with tools
                response = ai_service.complete_with_tools(
                    messages=conversation,
                    tools=tools,
                    max_tokens=4096,
                    temperature=0.7,
                    system_prompt=ASSISTANT_SYSTEM_PROMPT,
                )

                # Track usage
                total_usage["input_tokens"] += response.usage.input_tokens
                total_usage["output_tokens"] += response.usage.output_tokens

                # Check for errors
                if response.stop_reason == StopReason.ERROR:
                    return Response(
                        {"error": response.text or "AI request failed"},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )

                # If no tool calls, we're done
                if not response.has_tool_calls:
                    return Response({
                        "message": response.text or "",
                        "tool_calls": all_tool_calls,
                        "usage": total_usage,
                    })

                # Process tool calls
                # First, add the assistant message with tool calls to conversation
                assistant_message = self._build_assistant_message(
                    response, provider.provider_name
                )
                conversation.append(assistant_message)

                # Execute each tool and add results
                for tool_call in response.tool_calls:
                    logger.info(
                        f"Chat executing tool: {tool_call.name}",
                        extra={
                            "tool_name": tool_call.name,
                            "user_id": request.user.id,
                        },
                    )

                    # Execute the tool
                    result = executor.execute(tool_call.name, tool_call.arguments)

                    # Track the tool call
                    tool_info = {
                        "id": tool_call.id,
                        "name": tool_call.name,
                        "arguments": tool_call.arguments,
                        "success": result.success,
                        "result": result.data if result.success else None,
                        "error": result.error.message if result.error else None,
                    }
                    all_tool_calls.append(tool_info)

                    # Add tool result to conversation
                    tool_result_content = (
                        json.dumps(result.data)
                        if result.success
                        else f"Error: {result.error.message if result.error else 'Unknown error'}"
                    )
                    conversation.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": tool_result_content,
                    })

            # Max iterations reached
            logger.warning(
                f"Chat reached max tool iterations ({self.MAX_TOOL_ITERATIONS})",
                extra={"user_id": request.user.id},
            )
            return Response({
                "message": "I apologize, but I encountered too many steps while trying to answer your question. Please try rephrasing or breaking down your request.",
                "tool_calls": all_tool_calls,
                "usage": total_usage,
            })

        except ValueError as e:
            # No provider configured
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            logger.exception("Chat error", extra={"user_id": request.user.id})
            return Response(
                {"error": "An unexpected error occurred. Please try again."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def _build_assistant_message(
        self, response: Any, provider_name: str
    ) -> dict[str, Any]:
        """Build assistant message with tool calls for conversation history.

        Different providers have different formats for tool calls in messages.
        """
        if provider_name == "anthropic":
            # Anthropic format: content is a list of text and tool_use blocks
            content_blocks = []
            if response.text:
                content_blocks.append({"type": "text", "text": response.text})
            for tool_call in response.tool_calls:
                content_blocks.append({
                    "type": "tool_use",
                    "id": tool_call.id,
                    "name": tool_call.name,
                    "input": tool_call.arguments,
                })
            return {"role": "assistant", "content": content_blocks}
        else:
            # OpenAI format: tool_calls is a separate field
            return {
                "role": "assistant",
                "content": response.text or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    for tc in response.tool_calls
                ],
            }


class ConversationViewSet(viewsets.ModelViewSet):
    """ViewSet for managing AI conversations."""

    permission_classes = [IsAuthenticated, IsAIUser]

    def get_serializer_class(self):
        """Use appropriate serializer based on action."""
        if self.action == "list":
            return ConversationListSerializer
        if self.action in ["create", "update", "partial_update"]:
            return ConversationCreateSerializer
        return ConversationDetailSerializer

    def get_queryset(self):
        """Return conversations for the current user."""
        return Conversation.objects.filter(user=self.request.user).prefetch_related("messages")

    def perform_create(self, serializer):
        """Set the user on creation."""
        serializer.save(user=self.request.user)

    @action(detail=True, methods=["post"])
    def add_message(self, request: Request, pk=None) -> Response:
        """Add a message to the conversation.

        This is used to store messages after they've been processed.
        """
        conversation = self.get_object()
        serializer = ChatMessageSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save(conversation=conversation)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def set_active(self, request: Request, pk=None) -> Response:
        """Set this conversation as the active one."""
        conversation = self.get_object()
        conversation.is_active = True
        conversation.save()
        return Response({"message": "Conversation set as active"})

    @action(detail=False, methods=["get"])
    def active(self, request: Request) -> Response:
        """Get the user's active conversation or create one."""
        conversation = Conversation.objects.filter(
            user=request.user,
            is_active=True,
        ).first()

        if not conversation:
            # Create a new active conversation
            conversation = Conversation.objects.create(
                user=request.user,
                title="New Conversation",
                is_active=True,
            )

        serializer = ConversationDetailSerializer(conversation)
        return Response(serializer.data)

    @action(detail=True, methods=["delete"])
    def clear(self, request: Request, pk=None) -> Response:
        """Clear all messages from a conversation."""
        conversation = self.get_object()
        conversation.messages.all().delete()
        conversation.title = "New Conversation"
        conversation.save()
        return Response({"message": "Conversation cleared"})


class NotificationViewSet(viewsets.ModelViewSet):
    """ViewSet for managing user notifications."""

    permission_classes = [IsAuthenticated]
    serializer_class = NotificationSerializer
    http_method_names = ["get", "patch", "delete"]  # No create

    def get_queryset(self):
        """Return notifications for the current user."""
        return Notification.objects.filter(user=self.request.user)

    @action(detail=False, methods=["get"])
    def unread_count(self, request: Request) -> Response:
        """Get count of unread notifications."""
        count = Notification.objects.filter(
            user=request.user,
            is_read=False,
        ).count()
        return Response({"count": count})

    @action(detail=False, methods=["post"])
    def mark_all_read(self, request: Request) -> Response:
        """Mark all notifications as read."""
        Notification.objects.filter(
            user=request.user,
            is_read=False,
        ).update(is_read=True)
        return Response({"message": "All notifications marked as read"})

    @action(detail=True, methods=["post"])
    def mark_read(self, request: Request, pk=None) -> Response:
        """Mark a single notification as read."""
        notification = self.get_object()
        notification.is_read = True
        notification.save()
        return Response({"message": "Notification marked as read"})


class RecentSimulationsView(APIView):
    """Get user's recent simulations for the AI chat interface."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Get recent simulations for the user.

        Returns the last 10 simulations across all user's projects.

        #412 (release JD-A-001, ledger b12eaaf8): #405 put a 2s poller on
        this endpoint, and this view was still iterating full ``metrics``
        blobs in Python — the exact server-side O(N) decode the release
        removed from the simulations list, resurfacing here on every
        cadence tick. The two scalars the AI page renders are extracted
        database-side (the same KeyTransform pattern the simulations
        list's SQL-side projection uses), the blob is deferred and never
        materializes, and the wire shape is unchanged.
        """
        from django.db.models import F

        from apps.simulations.models import Simulation

        # Get user's simulations through their projects. `metrics` is
        # deferred: the two scalars come from the annotations below, and
        # the blob would otherwise be decoded per row on every 2s tick.
        simulations = (
            Simulation.objects.filter(project__owner=request.user)
            .select_related("project")
            .defer("metrics")
            .annotate(
                fd=F("metrics__fractal_dimension"),
                rg=F("metrics__radius_of_gyration"),
            )
            .order_by("-created_at")[:10]
        )

        data = [
            {
                "id": str(sim.id),
                "name": sim.name,
                "algorithm": sim.algorithm,
                "status": sim.status,
                "n_particles": sim.parameters.get("n_particles"),
                "project_id": str(sim.project.id),
                "project_name": sim.project.name,
                "created_at": sim.created_at.isoformat(),
                "completed_at": sim.completed_at.isoformat() if sim.completed_at else None,
                # The annotated scalars: present when the blob held the key
                # (a completed run), None when it did not (KeyTransform of
                # a missing key / a non-mapping blob reads as NULL — the
                # same null-safety the previous `if sim.metrics` guard
                # provided, without loading the blob).
                "metrics": {
                    "fractal_dimension": sim.fd,
                    "radius_of_gyration": sim.rg,
                }
                if sim.fd is not None or sim.rg is not None
                else None,
            }
            for sim in simulations
        ]

        return Response({"simulations": data})
