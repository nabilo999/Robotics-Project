// Adapted for the Stretch 4 Security Robot dashboard. See licenses/ and README.md.
import { SignallingMessage } from "shared/util";
import {
    setOperatorInteractionSocket,
    setOperatorVoiceInputRecording,
    setOperatorVoiceSessionToken,
    setOperatorVoiceSvc,
} from "shared/operatorVoiceSession";
import { BaseSignaling, SignalingProps } from "./Signaling";
import { localStretch, manualOrigin } from '../../../connection';
import io, { Socket } from "socket.io-client";

const RECLAIM_LIMIT = 5;
const RECLAIM_DELAY_MS = 400;

export class LocalSignaling extends BaseSignaling {
    private socket: Socket;
    private role: string;
    private readonly sessionId = crypto.randomUUID();
    private readonly managedLoopback = localStretch && manualOrigin() === "https://localhost:8443";
    private reclaimTimer: ReturnType<typeof setTimeout> | undefined;

    constructor(props: SignalingProps) {
        super(props);
        // Same trusted loopback HTTPS relay used by the main dashboard’s managed Teleoperation.
        const origin = this.managedLoopback
            ? window.location.origin
            : manualOrigin();
        this.socket = io(origin, {transports: ["websocket"], reconnection: false});
        this.socket.on("connect", () => {
            console.log("Connected to local socket");
            if (this.role === "robot") {
                this.reclaimRoom(() => this.join_as_robot(), 0);
            } else if (this.role === "operator") {
                this.reclaimRoom(() => this.join_as_operator(), 0);
            }
        });
        this.socket.on("signalling", (signal: SignallingMessage) => {
            this.onSignal(signal);
        });
        this.socket.on("bye", () => {
            this.onGoodbye();
        });
        this.socket.on("joined", () => {
            console.log(`Operator has joined the room. My role: ${this.role}.`);
            if (this.onRobotConnectionStart) this.onRobotConnectionStart();
        });
    }

    public configure(room_name: string): Promise<void> {
        return new Promise<void>((resolve) => {
            resolve();
        });
    }

    private reclaimRoom(join: () => Promise<boolean>, attempt: number) {
        if (this.reclaimTimer !== undefined) {
            clearTimeout(this.reclaimTimer);
            this.reclaimTimer = undefined;
        }
        join().then((joined) => {
            if (joined) return;
            if (attempt >= RECLAIM_LIMIT) {
                console.error("Local signaling room reclaim stopped");
                return;
            }
            this.reclaimTimer = setTimeout(
                () => this.reclaimRoom(join, attempt + 1),
                RECLAIM_DELAY_MS,
            );
        });
    }

    public join_as_robot(): Promise<boolean> {
        return new Promise<boolean>((resolve) => {
            this.socket.emit("join_as_robot", (response) => {
                if (response.success) {
                    this.role = "robot";
                }
                resolve(response.success);
            });
        });
    }

    public join_as_operator(): Promise<boolean> {
        return new Promise<boolean>((resolve) => {
            this.socket.emit(
                "join_as_operator",
                // The installed loopback server takes only the acknowledgement.
                ...(this.managedLoopback ? [] : [this.sessionId]),
                (response: {
                    success: boolean;
                    voiceSessionToken?: string;
                    voiceSvc?: boolean;
                    voiceInputRecording?: boolean;
                }) => {
                    if (response.success) {
                        this.role = "operator";
                        // @flag voice_control_interface
                        setOperatorVoiceSvc(Boolean(response.voiceSvc));
                        setOperatorInteractionSocket(this.socket);
                        if (response.voiceSessionToken) {
                            setOperatorVoiceSessionToken(
                                response.voiceSessionToken,
                            );
                        }
                        // @flag voice_input_recording
                        setOperatorVoiceInputRecording(
                            Boolean(response.voiceInputRecording),
                        );
                    }
                    resolve(response.success);
                },
            );
        });
    }

    public close() { this.leave(); this.socket.disconnect(); }

    public leave(): void {
        if (this.reclaimTimer !== undefined) {
            clearTimeout(this.reclaimTimer);
            this.reclaimTimer = undefined;
        }
        console.log(`Leaving. My role: ${this.role}.`);
        setOperatorVoiceSessionToken(undefined);
        // @flag voice_control_interface
        setOperatorVoiceSvc(false);
        setOperatorVoiceInputRecording(false);
        setOperatorInteractionSocket(null);
        this.socket.emit("bye", this.role);
    }

    public send(signal: SignallingMessage): void {
        this.socket.emit("signalling", signal);
    }
}
