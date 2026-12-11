# Stage 4: Emit Lifecycle Events in Assistant — Technical Plan

**Document Version:** 1.0  
**Date:** 2026-11-28  
**Status:** READ-ONLY — Awaiting Authorization  
**Previous Stages:** Stage 1 ✅ (Container Factory), Stage 2 ✅ (CLI Integration), Stage 3 ✅ (GUI Integration)

---

## 1. Objective & Scope

### 1.1 Objective
Implement emission of **lifecycle events** from `JarvisAssistant` through the global `EventBus` for key operational moments. This enables:
- Observability/monitoring of assistant state
- GUI/components to react to lifecycle transitions
- Telemetry correlation
- Debugging and audit trails

### 1.2 Scope
**IN SCOPE:**
- Add new event types to `Events` enum for assistant lifecycle
- Emit events from `JarvisAssistant` at key points:
  - `assistant.initialized` — after `initialize()` completes
  - `assistant.conversation.started` — when new conversation begins
  - `assistant.user_message.received` — when user message is processed
  - `assistant.response.started` — before streaming response begins
  - `assistant.response.completed` — after response fully persisted
  - `assistant.tool.executing` / `assistant.tool.completed` / `assistant.tool.failed` — tool lifecycle
  - `assistant.conversation.ended` — when conversation context closes
  - `assistant.shutdown` — during cleanup
- Ensure events carry structured payloads (conversation_id, metadata)
- Update GUI subscriptions to handle new events (optional enhancement)

**OUT OF SCOPE:**
- Modifying `CognitiveEngine`, `SystemMonitor`, `MCPManager` (they already emit their events)
- Changing existing `COGNITION_UPDATED`, `TELEMETRY_SAMPLE`, `agent.event` emissions
- Adding persistence of lifecycle events to database
- Implementing event replay or event sourcing

---

## 2. Files to Modify

### 2.1 Core Event Definitions
| File | Change Type | Description |
|------|-------------|-------------|
| `src/jarvis/core/events.py` | **Modify** | Add new `Events` enum values for assistant lifecycle |

### 2.2 Assistant Implementation
| File | Change Type | Description |
|------|-------------|-------------|
| `src/jarvis/assistant.py` | **Modify** | Emit lifecycle events at key points in `initialize()`, `ask()`, `ask_stream()`, and add `shutdown()` method |

### 2.3 GUI Integration (Optional Enhancement)
| File | Change Type | Description |
|------|-------------|-------------|
| `src/jarvis/gui.py` | **Modify** | Subscribe to new assistant lifecycle events for UI state updates |

### 2.4 Tests
| File | Change Type | Description |
|------|-------------|-------------|
| `tests/test_lifecycle_events.py` | **Create** | New test file for lifecycle event emission |

---

## 3. Dependencies from Previous Stages

### 3.1 Stage 1 (Container Factory) — REQUIRED
- `create_application_container()` registers `EventBus` as singleton
- `EventBus` available via `container.resolve(EventBus)` or global `event_bus`
- `Events` enum defined with existing event names

### 3.2 Stage 2 (CLI Integration) — REQUIRED
- CLI creates `ApplicationContainer` and passes to `JarvisAssistant`
- `JarvisAssistant` receives `container` parameter
- `Assistant` can resolve `EventBus` from container if needed (though global `event_bus` is used today)

### 3.3 Stage 3 (GUI Integration) — REQUIRED
- GUI creates `ApplicationContainer` and passes to `JarvisAssistant`
- GUI already subscribes to `TELEMETRY_SAMPLE`, `COGNITION_UPDATED`, `agent.event`
- GUI has `_setup_event_bus_subscriptions()` pattern to follow

---

## 4. Regression Risks

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| Breaking existing `EventBus` subscriptions in GUI | Low | High | New event names are additive; no existing handlers affected |
| Circular import `assistant.py` → `events.py` → `assistant.py` | Medium | Medium | Use late import pattern (`_get_event_bus()`) already established |
| Performance overhead from event publishing | Low | Low | Events only published if `has_subscribers()` returns True (existing pattern) |
| Async/sync mismatch in handlers | Medium | Medium | Follow existing `publish_threadsafe` pattern for sync contexts |
| Test flakiness from event timing | Medium | Medium | Use `IsolatedAsyncioTestCase`, mock `EventBus` in unit tests |

---

## 5. Required Tests

### 5.1 New Test File: `tests/test_lifecycle_events.py`

```python
class TestAssistantLifecycleEvents(IsolatedAsyncioTestCase):
    """Testes de emissão de eventos de ciclo de vida do Assistant."""
    
    async def test_initialize_emits_initialized_event(self):
        """initialize() deve emitir assistant.initialized após concluir."""
        
    async def test_ask_stream_emits_conversation_started(self):
        """ask_stream() deve emitir assistant.conversation.started ao criar conversa."""
        
    async def test_ask_stream_emits_user_message_received(self):
        """ask_stream() deve emitir assistant.user_message.received com texto."""
        
    async def test_ask_stream_emits_response_started(self):
        """ask_stream() deve emitir assistant.response.started antes de stream."""
        
    async def test_ask_stream_emits_response_completed(self):
        """ask_stream() deve emitir assistant.response.completed ao persistir."""
        
    async def test_tool_execution_emits_tool_events(self):
        """Execução de ferramentas deve emitir assistant.tool.executing/completed/failed."""
        
    async def test_shutdown_emits_shutdown_event(self):
        """shutdown() deve emitir assistant.shutdown."""
        
    async def test_events_carries_correct_payload(self):
        """Payloads devem conter conversation_id, metadata relevante."""
        
    async def test_events_only_published_when_subscribers_exist(self):
        """has_subscribers() check deve evitar overhead quando ninguém escuta."""
```

### 5.2 Integration Tests (existing patterns)
- Verify CLI path emits events correctly
- Verify GUI path receives events correctly
- Verify container resolution still works

---

## 6. Dependencies with Stages 5 & 6

### 6.1 Stage 5: Register Database/CognitiveEngine/MCPManager in Container
- **Already Done in Stage 1** — These are registered in `create_application_container()`
- Stage 4 events may reference `Database` (conversation_id) but don't require new registrations

### 6.2 Stage 6: Update Assistant to Resolve Database/Cognition/MCP from Container
- **Current State:** `JarvisAssistant` creates `Database`, `CognitiveEngine`, `MCPManager` directly in `__init__` (lines 73, 103, 106)
- **Future Change:** Stage 6 will make Assistant resolve these from container
- **Impact on Stage 4:** Lifecycle events should use `self.database` (current) but be designed to work when resolved from container (future). No conflict.

### 6.3 Coordination Notes
- Stage 4 events will carry `conversation_id` from `self.database` — this works today and will work after Stage 6
- If Stage 6 changes `self.database` to be resolved from container, event emission logic remains unchanged
- Event payload structure should be stable across Stages 4-6

---

## 7. Implementation Plan — Small Steps

### Step 1: Extend Events Enum (events.py)
```python
# Add to Events class in src/jarvis/core/events.py
ASSISTANT_INITIALIZED = "assistant.initialized"
ASSISTANT_CONVERSATION_STARTED = "assistant.conversation.started"
ASSISTANT_USER_MESSAGE_RECEIVED = "assistant.user_message.received"
ASSISTANT_RESPONSE_STARTED = "assistant.response.started"
ASSISTANT_RESPONSE_COMPLETED = "assistant.response.completed"
ASSISTANT_TOOL_EXECUTING = "assistant.tool.executing"
ASSISTANT_TOOL_COMPLETED = "assistant.tool.completed"
ASSISTANT_TOOL_FAILED = "assistant.tool.failed"
ASSISTANT_CONVERSATION_ENDED = "assistant.conversation.ended"
ASSISTANT_SHUTDOWN = "assistant.shutdown"
```

### Step 2: Add Helper for EventBus Access (assistant.py)
```python
# Add late-import helper (pattern from cognition.py, telemetry.py)
def _get_event_bus() -> tuple[Any, Any] | tuple[None, None]:
    try:
        from jarvis.core.events import event_bus, Events
        return event_bus, Events
    except Exception:
        return None, None
```

### Step 3: Emit `assistant.initialized` in `initialize()`
```python
async def initialize(self) -> None:
    await self.database.initialize_async()
    await self.database.sync_providers_async(self.config.providers)
    
    # Emit lifecycle event
    bus_events = _get_event_bus()
    bus = bus_events[0]
    Events = bus_events[1]
    if bus and Events and bus.has_subscribers(Events.ASSISTANT_INITIALIZED):
        bus.publish_threadsafe(Events.ASSISTANT_INITIALIZED, {
            "config_default_provider": self.config.default_provider,
            "agent_enabled": self.config.agent.enabled,
        })
```

### Step 4: Emit Conversation/Message Events in `ask_stream()`
- At conversation creation: `ASSISTANT_CONVERSATION_STARTED`
- After adding user message: `ASSISTANT_USER_MESSAGE_RECEIVED`
- Before streaming: `ASSISTANT_RESPONSE_STARTED`
- After persistence: `ASSISTANT_RESPONSE_COMPLETED`

### Step 5: Emit Tool Events in Agent Loop (or via AgentEventEmitter)
- Option A: Emit from `ToolAgent.run_stream()` in `agent/loop.py` (more granular)
- Option B: Emit from `JarvisAssistant.ask_stream()` wrapping agent events (simpler)
- **Recommendation:** Option A — emit from `ToolAgent` since it already has `event_emitter`

### Step 6: Add `shutdown()` Method to Assistant
```python
async def shutdown(self) -> None:
    """Encerra recursos e emite evento de shutdown."""
    # Emit shutdown event
    bus_events = _get_event_bus()
    bus = bus_events[0]
    Events = bus_events[1]
    if bus and Events and bus.has_subscribers(Events.ASSISTANT_SHUTDOWN):
        bus.publish_threadsafe(Events.ASSISTANT_SHUTDOWN, {
            "active_conversation_id": self.active_conversation_id,
        })
    
    # Existing cleanup
    try:
        self.mcp.shutdown()
    except Exception:
        pass
```

### Step 7: Call `shutdown()` from CLI and GUI
- CLI: In `async_main()` after chat completes
- GUI: In `JarvisBackend.shutdown()`

### Step 8: Write Tests
- Create `tests/test_lifecycle_events.py` with test cases from Section 5

### Step 9: (Optional) GUI Subscriptions
- Add handlers in `JarvisBackend._setup_event_bus_subscriptions()`
- Emit Qt signals for UI state (e.g., "Assistant Ready", "Processing...")

---

## 8. Event Payload Specifications

| Event | Payload Fields |
|-------|----------------|
| `assistant.initialized` | `config_default_provider`, `agent_enabled` |
| `assistant.conversation.started` | `conversation_id`, `title` |
| `assistant.user_message.received` | `conversation_id`, `message_length`, `has_attachments` |
| `assistant.response.started` | `conversation_id`, `provider`, `model`, `streaming` |
| `assistant.response.completed` | `conversation_id`, `provider`, `model`, `response_length`, `tool_calls_count` |
| `assistant.tool.executing` | `conversation_id`, `tool_name`, `arguments_preview` |
| `assistant.tool.completed` | `conversation_id`, `tool_name`, `success`, `duration_ms` |
| `assistant.tool.failed` | `conversation_id`, `tool_name`, `error` |
| `assistant.conversation.ended` | `conversation_id`, `message_count`, `duration_seconds` |
| `assistant.shutdown` | `active_conversation_id`, `uptime_seconds` |

---

## 9. Acceptance Criteria

1. ✅ All new event names added to `Events` enum
2. ✅ `JarvisAssistant.initialize()` emits `assistant.initialized`
3. ✅ `JarvisAssistant.ask_stream()` emits conversation/message/response events
4. ✅ Tool execution emits tool lifecycle events (via `ToolAgent` or `Assistant`)
5. ✅ `JarvisAssistant.shutdown()` emits `assistant.shutdown`
6. ✅ CLI and GUI call `shutdown()` on exit
7. ✅ All 430 existing tests still pass
8. ✅ New tests in `test_lifecycle_events.py` pass (8+ tests)
9. ✅ Events only published when subscribers exist (`has_subscribers()` check)
10. ✅ No circular imports introduced

---

## 10. Authorization Request

**Ready for authorization to proceed with Stage 4 implementation.**

The plan follows the established patterns from Stages 1-3:
- Late imports to avoid circular dependencies
- `has_subscribers()` check before publishing
- `publish_threadsafe()` for thread-safe emission
- Structured payloads with `conversation_id` correlation
- Minimal, focused changes to `assistant.py` and `events.py`

**Please authorize with:** "AUTORIZO O INÍCIO DA STAGE 4 — LIFECYCLE EVENTS"