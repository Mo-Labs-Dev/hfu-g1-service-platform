import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.demonstrations import router as demonstrations_router
from app.api.executions import router as executions_router
from app.api.interaction import router as interaction_router
from app.api.navigation import router as navigation_router
from app.api.physical_robot import router as physical_robot_router
from app.api.vision import router as vision_router
from app.api.workflows import router as workflows_router
from app.api.mission import router as mission_router
from app.api.lab_map import router as lab_map_router
from app.api.runs import router as runs_router
from app.api.sim import router as sim_router
from app.api.app_config import router as app_config_router
from app.api.dashboard import router as dashboard_router
from app.api.feedback import router as feedback_router
from app.api.safety import router as safety_router
from app.api.attract import router as attract_router
from app.api.pick import router as pick_router
from app.api.task import router as task_router
from app.api.voice import router as voice_router
from app.api.interaction_control import router as interaction_control_router
from app.api.interaction_control import cards_router as talk_cards_router
from app.api.studio_plus import router as studio_plus_router
from app.api.autonomy import router as autonomy_router
from app.api.system_page import router as system_page_router
from app.api.robots import router as robots_router
from app.api.auth import middleware as auth_middleware, router as auth_router
from app.api.settings import public as settings_public_router, admin as settings_admin_router
from app.api.greeter import router as greeter_router
from app.api.dance import router as dance_router
from app.api.websocket import manager, router as websocket_router
from app.api.visitor_safety import router as visitor_safety_router
from app.api.visitor_welcome import router as visitor_welcome_router
from app.api.study import router as study_router, page_router as study_page_router
from app.api.vr import router as vr_router
from app.api.lab_visit import router as lab_visit_router, page_router as lab_page_router
from app.api.visitor_guidance import (
    router as visitor_guidance_router,
    guidance_service,
)

from app.db.database import close_database
from app.robot.hybrid_g1 import HybridG1
from app.services.demonstration_service import DemonstrationService
from app.services.execution_service import execution_service
from app.services.visitor_camera_service import (
    visitor_camera_service,
)
from app.services.visitor_speech_service import (
    visitor_speech_service,
)
from app.tasks.engine import TaskEngine


# Automatic camera welcome (person detected -> G1 greets + app shows welcome).
# Off by default. Start the backend with G1_AUTO_WELCOME=1 to enable it.
AUTO_WELCOME = os.getenv("G1_AUTO_WELCOME", "0") == "1"


async def handle_task_event(event: dict) -> None:
    try:
        await execution_service.record_event(event)
    except Exception as error:
        print(f"[EXECUTION HISTORY ERROR] {error}")

    await manager.broadcast(event)


@asynccontextmanager
async def lifespan(app: FastAPI):
    robot = HybridG1()
    await robot.connect()

    task_engine = TaskEngine(
        robot,
        event_handler=handle_task_event,
    )

    demonstration_service = DemonstrationService(
        task_engine
    )

    app.state.robot = robot
    app.state.task_engine = task_engine
    app.state.demonstration_service = demonstration_service
    app.state.execution_service = execution_service
    app.state.visitor_camera_service = visitor_camera_service
    app.state.visitor_speech_service = visitor_speech_service
    app.state.visitor_guidance_service = guidance_service

    if AUTO_WELCOME:
        await visitor_camera_service.start()
        await visitor_speech_service.start()

    # Battery warnings (G1 speaks + apps show a warning), see services/battery_watch.py
    import asyncio
    from app.services import battery_watch
    battery_task = asyncio.create_task(battery_watch.run_forever())
    # Attract mode (off by default, switched on in Studio -> Visitor App)
    from app.services import attract_service
    attract_task = asyncio.create_task(attract_service.run_forever())
    # "Hey G1": G1's own microphone, always on (G1_VOICE_LISTENER=0 to switch off)
    from app.services import voice_listener
    voice_listener.start(asyncio.get_running_loop())
    # Studio -> Interaction page: live log of every conversation turn (app, G1 mic, Studio)
    from app.services import interaction_control
    _loop = asyncio.get_running_loop()

    def _push(ev):
        try:
            asyncio.run_coroutine_threadsafe(manager.broadcast(ev), _loop)
        except Exception:
            pass
    interaction_control.broadcaster = _push
    from app.services import talk_cards_service
    talk_cards_service.broadcaster = _push
    # Show mode runner + live activity feed / walk recorder (Studio -> Show mode, Live view)
    from app.services import activity_service, show_service
    activity_service.broadcaster = _push
    show_service.get_runner(_loop, _push)
    activity_task = asyncio.create_task(activity_service.run_forever())
    mission_schedule_task = asyncio.create_task(show_service.run_scheduler())
    from app.services import greeter_service
    greeter_task = asyncio.create_task(greeter_service.run_forever())
    # health watchdog (self-healing) + G1 brain (Studio -> Autonomy)
    from app.services import brain_service, health_service
    health_service.start(_push)
    brain_service.start(_push)
    health_task = asyncio.create_task(health_service.run_forever())
    brain_task = asyncio.create_task(brain_service.run_forever())
    # personal space: "please keep your distance" (voice + full page in the visitor app)
    from app.services import space_service
    space_service.start(_push)
    space_task = asyncio.create_task(space_service.run_forever())

    print("[G1 Platform] Backend started")
    if AUTO_WELCOME:
        print("[G1 Platform] Visitor camera worker started")
        print("[G1 Platform] Visitor speech dispatcher started")
    else:
        print("[G1 Platform] Automatic camera welcome OFF (set G1_AUTO_WELCOME=1 to enable)")
    print("[G1 Platform] Hybrid workflow adapter ready")
    print("[G1 Platform] Physical speech enabled")
    print("[G1 Platform] Navigation remains simulated")

    try:
        yield
    finally:
        battery_task.cancel()
        attract_task.cancel()
        activity_task.cancel()
        mission_schedule_task.cancel()
        greeter_task.cancel()
        health_task.cancel()
        brain_task.cancel()
        space_task.cancel()
        if show_service.runner is not None:
            show_service.runner.stop()
        voice_listener.stop()
        await guidance_service.shutdown()
        if AUTO_WELCOME:
            await visitor_speech_service.stop()
            await visitor_camera_service.stop()
        await robot.disconnect()
        await close_database()
        print("[G1 Platform] Backend stopped")


app = FastAPI(
    title="G1 Thesis Platform API",
    description=(
        "Backend API for the Unitree G1 humanoid "
        "robot guidance and demonstration platform."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# Robo Studio login + roles (added BEFORE CORS so CORS stays the outer layer and 401/403 carry CORS headers)
app.middleware("http")(auth_middleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    # Studio opened from another PC in the lab network (e.g. http://10.150.68.160:3000)
    allow_origin_regex=r"http://(10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(demonstrations_router)
app.include_router(navigation_router)
app.include_router(websocket_router)
app.include_router(workflows_router)
app.include_router(executions_router)
app.include_router(interaction_router)
app.include_router(physical_robot_router)
app.include_router(visitor_safety_router)
app.include_router(vision_router)
app.include_router(visitor_welcome_router)
app.include_router(visitor_guidance_router)
app.include_router(mission_router)
app.include_router(lab_map_router)
app.include_router(runs_router)
app.include_router(sim_router)
app.include_router(app_config_router)
app.include_router(dashboard_router)
app.include_router(feedback_router)
app.include_router(safety_router)
app.include_router(attract_router)
app.include_router(pick_router)
app.include_router(task_router)
app.include_router(voice_router)
app.include_router(interaction_control_router)
app.include_router(talk_cards_router)
app.include_router(studio_plus_router)
app.include_router(autonomy_router)
app.include_router(system_page_router)
app.include_router(robots_router)
app.include_router(auth_router)
app.include_router(greeter_router)
app.include_router(dance_router)
app.include_router(settings_public_router)
app.include_router(settings_admin_router)
app.include_router(study_router)
app.include_router(study_page_router)   # /visit - audience page (visitors' phones)
app.include_router(vr_router)
app.include_router(lab_visit_router)
app.include_router(lab_page_router)   # /lab - permanent visitor page


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "platform": "G1 Thesis Platform",
        "mode": "simulation",
        "speech_mode": "physical",
        "navigation_mode": "simulation",
    }


@app.get("/api/robot/status")
async def robot_status():
    return await app.state.robot.get_status()


@app.get("/api/visitor-camera/status")
async def visitor_camera_status():
    return visitor_camera_service.status()


@app.get("/api/visitor-speech/status")
async def visitor_speech_status():
    return visitor_speech_service.status()