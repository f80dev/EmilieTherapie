import { HttpInterceptorFn } from '@angular/common/http';
import { environment } from '../environments/environment';

/**
 * Redirige les appels `/api/...` vers le proxy FastAPI
 * (server/unified_proxy.py) déployé sur Cloud Run.
 */
export const apiInterceptor: HttpInterceptorFn = (req, next) => {
  if (req.url.startsWith('/api')) {
    const newUrl = `${environment.apiBaseUrl}${req.url}`;
    const newReq = req.clone({ url: newUrl });
    return next(newReq);
  }
  return next(req);
};
