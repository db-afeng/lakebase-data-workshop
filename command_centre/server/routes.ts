import type { Application, Request, Response } from 'express';
import type { LivePoller } from './live/poller';

export function registerRoutes(app: Application, poller: LivePoller) {
  // Server-sent events: one long-lived stream per viewer, all fed by the same poller.
  app.get('/api/live/stream', (req: Request, res: Response) => {
    res.status(200);
    res.setHeader('Content-Type', 'text/event-stream');
    res.setHeader('Cache-Control', 'no-cache, no-transform');
    res.setHeader('Connection', 'keep-alive');
    res.setHeader('X-Accel-Buffering', 'no');
    res.flushHeaders();
    res.write('retry: 2000\n\n');
    poller.addClient(res);
    req.on('close', () => poller.removeClient(res));
  });

  // Current state in one JSON document (handy for curl and smoke tests).
  app.get('/api/live/frame', (_req: Request, res: Response) => {
    res.json(poller.snapshot());
  });

  app.get('/api/live/queries', (_req: Request, res: Response) => {
    res.json(poller.renderedQueries());
  });

  app.get('/api/me', (req: Request, res: Response) => {
    res.json({ email: (req.header('x-forwarded-email') || '').toLowerCase() || null });
  });
}
