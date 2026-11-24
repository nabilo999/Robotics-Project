"""Run the upstream map editor on loopback with a private sample map."""

from pathlib import Path

from fastapi.responses import JSONResponse
from PIL import Image, ImageDraw
import uvicorn

from stretch4_nav_webapp.app import create_app, load_config
from stretch4_nav_webapp.process_manager import ProcessManager
from stretch4_nav_webapp.robot_link import RobotLink


TESTING = Path(__file__).resolve().parent


def seed_map(maps: Path) -> None:
    sample = maps / "sample-floor"
    sample.mkdir(parents=True, exist_ok=True)
    image_path = sample / "map.pgm"
    if not image_path.exists():
        image = Image.new("L", (240, 164), 205)
        draw = ImageDraw.Draw(image)
        draw.rectangle((14, 14, 225, 149), fill=254, outline=0, width=3)
        walls = [
            (14, 61, 56, 64), (77, 61, 152, 64), (174, 61, 225, 64),
            (92, 14, 95, 61), (145, 14, 148, 61),
            (14, 100, 38, 103), (60, 100, 109, 103), (130, 100, 225, 103),
            (76, 103, 79, 149), (151, 103, 154, 149),
            (25, 24, 40, 41), (191, 22, 214, 31), (166, 120, 195, 136),
        ]
        for wall in walls:
            draw.rectangle(wall, fill=0)
        image.save(image_path)
    yaml_path = sample / "map.yaml"
    if not yaml_path.exists():
        yaml_path.write_text(
            "image: map.pgm\nmode: trinary\nresolution: 0.05\n"
            "origin: [-6.0, -4.1, 0.0]\nnegate: 0\n"
            "occupied_thresh: 0.65\nfree_thresh: 0.196\n",
            encoding="utf-8",
        )


def main() -> None:
    maps = TESTING / "preview-maps"
    seed_map(maps)
    config = load_config()
    processes = ProcessManager()
    robot = RobotLink(processes, config, connected=False, manage_rosbridge=False)
    app = create_app(
        config=config, maps_dir=maps, process_manager=processes, robot_link=robot,
    )

    @app.middleware("http")
    async def keep_preview_disconnected(request, call_next):
        if request.url.path == "/api/robot/connection" and request.method == "POST":
            return JSONResponse(
                {"detail": "Robot connection is unavailable in this offline preview."},
                status_code=409,
            )
        return await call_next(request)

    uvicorn.run(app, host="127.0.0.1", port=8080)


if __name__ == "__main__":
    main()
