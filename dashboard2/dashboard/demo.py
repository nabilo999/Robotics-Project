"""Serve Hello Robot's map storage API for the checkpoint's local demo."""
from pathlib import Path
import uvicorn
from fastapi.responses import JSONResponse
from fastapi.middleware.gzip import GZipMiddleware
from stretch4_nav_webapp.app import create_app, load_config
from stretch4_nav_webapp.process_manager import ProcessManager
from stretch4_nav_webapp.robot_link import RobotLink
from stretch4_nav_webapp.presentation import FRONT, HALLWAY, INSPECT, TURN, REENTRY
from monitoring_service import DemoRobot, Monitoring, register_monitoring

config = load_config()
processes = ProcessManager()
app = create_app(config=config, maps_dir=Path(__file__).parent.resolve() / "maps",
                 process_manager=processes,
                 robot_link=RobotLink(processes, config, connected=False, manage_rosbridge=False))
register_monitoring(app, Monitoring(DemoRobot(), initial_mode="teleoperate"))
app.add_middleware(GZipMiddleware, minimum_size=4096, compresslevel=1)

@app.get("/api/rehearsal")
def rehearsal():
    loop = [FRONT, *HALLWAY]
    return {"hallway": loop, "inspection": [FRONT, INSPECT, FRONT],
            "slow_start": loop.index(TURN), "slow_end": loop.index(REENTRY)}


@app.middleware("http")
async def offline_routes(request, call_next):
    path = request.url.path
    if path.startswith(("/api/maps/", "/api/monitoring")) or path == "/api/maps" or (
        request.method == "GET" and path in {"/api/status", "/api/health", "/api/rehearsal"}
    ):
        return await call_next(request)
    return JSONResponse({"detail": "This service is the offline map library."}, status_code=409)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8094)

