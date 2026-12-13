// type ขั้นต่ำของ roslib 1.4 ที่ใช้ในโปรเจกต์นี้
declare module 'roslib' {
  namespace ROSLIB {
    class Ros {
      constructor(opts: { url?: string });
      on(event: 'connection' | 'close' | 'error', cb: (e?: unknown) => void): void;
      close(): void;
      isConnected: boolean;
    }
    class Topic<T = any> {
      constructor(opts: {
        ros: Ros; name: string; messageType: string;
        throttle_rate?: number; queue_length?: number; compression?: string;
      });
      subscribe(cb: (msg: T) => void): void;
      unsubscribe(cb?: (msg: T) => void): void;
      publish(msg: T): void;
      advertise(): void;
      unadvertise(): void;
    }
    class Service<Req = any, Res = any> {
      constructor(opts: { ros: Ros; name: string; serviceType: string });
      callService(req: Req, cb: (res: Res) => void, failed?: (err: string) => void): void;
    }
    class Param {
      constructor(opts: { ros: Ros; name: string });
      get(cb: (value: any) => void, failed?: (err: string) => void): void;
    }
  }
  const ROSLIB: { Ros: typeof ROSLIB.Ros; Topic: typeof ROSLIB.Topic; Param: typeof ROSLIB.Param; Service: typeof ROSLIB.Service };
  export default ROSLIB;
}
