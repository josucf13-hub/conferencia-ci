'use dom';
// O mapa em que a Empresa arrasta o marcador até o portão (#94b). `use dom`: na web é um componente comum; no app
// instalado o Expo o abre num WebView, com a biblioteca dentro do app. Só importe por `lazy`: é a peça mais pesada.
// maplibre-gl fica na linha 5: a 6 exige WebGL2, que falta em Android antigo, e pede configurar o worker à mão.
import maplibregl from 'maplibre-gl';
import { useEffect, useRef } from 'react';

import type { Ponto } from './ponto';

// As regras do maplibre-gl.css 5.24.2 que este mapa usa. Importar o arquivo o poria na página de todo mundo: o Expo
// junta todo CSS no index.html. Controle novo no mapa pede a regra dele aqui.
const CSS = `
.maplibregl-map{font:12px/20px Helvetica Neue,Arial,Helvetica,sans-serif;overflow:hidden;position:relative;-webkit-tap-highlight-color:transparent}
.maplibregl-canvas{left:0;position:absolute;top:0}
.maplibregl-canvas-container,.maplibregl-canvas-container .maplibregl-canvas{touch-action:pan-x pan-y}
.maplibregl-canvas:focus-visible{outline:3px solid #0096ff;outline-offset:-3px}
.maplibregl-ctrl-bottom-left,.maplibregl-ctrl-bottom-right,.maplibregl-ctrl-top-left,.maplibregl-ctrl-top-right{pointer-events:none;position:absolute;z-index:2}
.maplibregl-ctrl-top-left{left:0;top:0}
.maplibregl-ctrl-top-right{right:0;top:0}
.maplibregl-ctrl-bottom-left{bottom:0;left:0}
.maplibregl-ctrl-bottom-right{bottom:0;right:0}
.maplibregl-ctrl{pointer-events:auto}
.maplibregl-ctrl-group{background:#fff;border-radius:4px;box-shadow:0 0 0 2px rgba(0,0,0,.1);margin:10px}
.maplibregl-ctrl-group button{background:transparent;border:0;color:#222;cursor:pointer;display:block;font-size:24px;height:44px;padding:0;width:44px}
.maplibregl-ctrl-group button+button{border-top:1px solid #ddd}
.maplibregl-ctrl-group button:focus-visible{outline:3px solid #0096ff}
.maplibregl-ctrl-group button:disabled{cursor:not-allowed;opacity:.3}
.maplibregl-ctrl-zoom-in .maplibregl-ctrl-icon::before{content:"+"}
.maplibregl-ctrl-zoom-out .maplibregl-ctrl-icon::before{content:"−"}
.maplibregl-ctrl-attrib{background:hsla(0,0%,100%,.8);padding:0 5px}
.maplibregl-ctrl-attrib-button{display:none}
.maplibregl-ctrl-attrib a{color:rgba(0,0,0,.75)}
.maplibregl-marker{cursor:grab;left:0;position:absolute;top:0;touch-action:none;will-change:transform}
.maplibregl-cooperative-gesture-screen{align-items:center;background:rgba(0,0,0,.4);color:#fff;display:flex;font-size:1.4em;inset:0;justify-content:center;line-height:1.2;opacity:0;padding:1rem;pointer-events:none;position:absolute;transition:opacity 1s ease 1s;z-index:3}
.maplibregl-cooperative-gesture-screen.maplibregl-show{opacity:1;transition:opacity .05s}
.maplibregl-cooperative-gesture-screen .maplibregl-mobile-message{display:none}
@media (hover:none),(pointer:coarse){.maplibregl-cooperative-gesture-screen .maplibregl-desktop-message{display:none}.maplibregl-cooperative-gesture-screen .maplibregl-mobile-message{display:block}}
`;

const BRASIL: [number, number, number, number] = [-74, -34, -34.7, 5.3];

export type Props = {
  nome: string;
  centro: Ponto | null; // sem ponto do CEP, abre no Brasil inteiro e o primeiro toque põe o marcador
  raio: number;
  altura: number;
  cor: string; // do marcador
  buscar: (caminho: string) => Promise<string>; // um pedaço do mapa em data URL
  mover?: (latitude: number, longitude: number) => Promise<void>; // sem ele o mapa só mostra (#103)
  falhou: () => Promise<void>;
  dom?: import('expo/dom').DOMProps;
};

export default function Mapa({ nome, centro, raio, altura, cor, buscar, mover, falhou }: Props) {
  const caixa = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let desenhou = false;
    // `rota://` é o nome dos pedaços no estilo que o servidor manda: nenhum endereço de fora chega aqui.
    maplibregl.addProtocol('rota', async ({ url, type }) => {
      const caminho = decodeURI(url.slice('rota://'.length));
      const quadrado = /^\d/.test(caminho);
      try {
        const resposta = await fetch(await buscar(caminho));
        const data = type === 'json' ? await resposta.json() : await resposta.arrayBuffer();
        desenhou ||= quadrado;
        return { data };
      } catch (erro) {
        // Letra, ícone ou um quadrado que falta não atrapalham; nada na tela, sim.
        if (!desenhou && (quadrado || caminho === 'estilo')) falhou();
        throw erro;
      }
    });
    let mapa: maplibregl.Map;
    try {
      mapa = new maplibregl.Map({
        container: caixa.current!,
        style: 'rota://estilo',
        // O círculo do CEP inteiro na tela: raio grande abre afastado.
        bounds: centro ? maplibregl.LngLatBounds.fromLngLat(new maplibregl.LngLat(centro.longitude, centro.latitude), Math.max(raio, 100)) : BRASIL,
        maxZoom: 19,
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
        fadeDuration: 0,
        pixelRatio: Math.min(devicePixelRatio, 2), // menos memória de vídeo no celular
        cooperativeGestures: true, // um dedo rola a tela, dois movem o mapa
        attributionControl: { compact: false },
        locale: {
          'Map.Title': `Mapa da ${nome}${mover ? '. Para marcar sem arrastar, use os botões depois do mapa' : ''}`,
          'Marker.Title': `Marcador da ${nome}`,
          'NavigationControl.ZoomIn': 'Aproximar',
          'NavigationControl.ZoomOut': 'Afastar',
          'CooperativeGesturesHandler.MobileHelpText': 'Use dois dedos para mover o mapa',
          'CooperativeGesturesHandler.WindowsHelpText': 'Segure Ctrl e role para aproximar',
          'CooperativeGesturesHandler.MacHelpText': 'Segure ⌘ e role para aproximar',
        },
      });
    } catch {
      falhou(); // aparelho sem WebGL
      return;
    }
    mapa.touchZoomRotate.disableRotation();
    mapa.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    const marcador = new maplibregl.Marker({ draggable: !!mover, color: cor });
    const avisar = () => {
      const { lat, lng } = marcador.getLngLat().wrap();
      mapa.easeTo({ center: [lng, lat] }); // o "+" aproxima do marcador, sem precisar de dois dedos
      mover!(Number(lat.toFixed(6)), Number(lng.toFixed(6)));
    };
    if (centro) marcador.setLngLat([centro.longitude, centro.latitude]).addTo(mapa);
    marcador.on('dragend', avisar);
    if (mover) mapa.on('click', ({ lngLat }) => {
      marcador.setLngLat(lngLat).addTo(mapa);
      avisar();
    });
    return () => {
      desenhou = true; // resposta atrasada depois de fechar não conta como falha
      mapa.remove();
    };
  }, []);

  return (
    <>
      <style>{CSS}</style>
      <div ref={caixa} style={{ width: '100%', height: altura }} />
    </>
  );
}
