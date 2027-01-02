// A foto ao vivo do registro (#100), igual na web e no app instalado: só a câmera, sem abrir a galeria.
import { CameraView, useCameraPermissions } from 'expo-camera';
import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';

import { esquecerEscolhidos } from './arquivo';
import { Botao, useAcao } from './componentes';
import { MARCA } from './identidade';
import { Aviso, botoes, Texto } from './pecas';

const SEM_CAMERA = `Não conseguimos abrir a câmera. Libere a câmera para o ${MARCA.nome} nos ajustes do aparelho e abra de novo.`;
const LADO = 1280; // o bastante para ler uma placa; a foto inteira da câmera pesa demais para o sinal da estrada

/** O menor tamanho da câmera com pelo menos 1280 no lado maior; sem um assim, o padrão dela. */
export function tamanhoDaFoto(tamanhos: string[]) {
  const lados = (t: string) => Math.max(...t.split('x').map(Number));
  return tamanhos.filter((t) => /^\d+x\d+$/.test(t) && lados(t) >= LADO).sort((a, b) => lados(a) - lados(b))[0];
}

export function Foto({ pedido, aoTirar, cancelar }: { pedido: string; aoTirar: (base64: string) => Promise<void>; cancelar: () => void }) {
  const camera = useRef<CameraView>(null);
  const [permissao, pedirPermissao] = useCameraPermissions();
  const [pronta, setPronta] = useState(false);
  const [tamanho, setTamanho] = useState<string>();
  const [falhou, setFalhou] = useState(false);
  const { erro, ocupado, agir } = useAcao();
  const falta = permissao && !permissao.granted;
  useEffect(() => {
    if (falta) pedirPermissao().then((p) => setFalhou(!p.granted));
  }, [falta]);
  const tirar = () =>
    agir(async () => {
      const foto = await camera.current?.takePictureAsync({ quality: 0.5, base64: true, imageType: 'jpg' }).catch(() => undefined);
      esquecerEscolhidos(); // a câmera do celular deixa a foto também num arquivo
      if (!foto?.base64) throw new Error('A câmera não respondeu. Tente de novo.');
      await aoTirar(foto.base64.replace(/^data:[^,]*,/, '')); // na web vem como data URL
    });
  return (
    <View style={{ width: '100%', gap: 14 }}>
      <Texto>{pedido}</Texto>
      {permissao?.granted && !falhou && (
        <CameraView
          ref={camera}
          style={{ width: '100%', maxWidth: 360, aspectRatio: 3 / 4 }}
          pictureSize={tamanho}
          onCameraReady={() => {
            setPronta(true);
            camera.current?.getAvailablePictureSizesAsync().then((t) => setTamanho(tamanhoDaFoto(t)), () => {});
          }}
          onMountError={() => setFalhou(true)}
        />
      )}
      <Aviso texto={falhou ? SEM_CAMERA : erro} />
      <Botao e={botoes} texto={ocupado ? 'Registrando...' : 'Tirar a foto e registrar'} ocupado={ocupado || !pronta} acao={tirar} />
      <Botao e={botoes} secundario texto="Voltar sem registrar" acao={cancelar} />
    </View>
  );
}
