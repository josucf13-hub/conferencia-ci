// O QR do CT-e e do MDF-e (o texto vem do XML assinado, rota.emissor.dacte.qrcode), desenhado na web.
import { BrowserQRCodeSvgWriter } from '@zxing/browser';
import { createElement, useMemo } from 'react';

const LADO = 280;
export function Qr({ texto, rotulo }: { texto: string; rotulo: string }) {
  const svg = useMemo(() => {
    const desenho = new BrowserQRCodeSvgWriter().write(texto, LADO, LADO);
    desenho.setAttribute('viewBox', `0 0 ${LADO} ${LADO}`); // encolhe no celular estreito sem cortar
    desenho.setAttribute('style', 'max-width:100%;height:auto');
    return desenho.outerHTML;
  }, [texto]);
  return createElement('div', { role: 'img', 'aria-label': rotulo, style: { lineHeight: 0 }, dangerouslySetInnerHTML: { __html: svg } });
}
