// A câmera que lê o código de barras da DANFE no app instalado (#99). Mesmo contrato da web (leitor.tsx): para na
// primeira chave boa e mostra o aviso de dígito errado ou de chave em outra Nota.
import { CameraView, useCameraPermissions } from 'expo-camera';
import { useEffect, useRef, useState } from 'react';
import { Pressable, Text, View, type TextStyle } from 'react-native';

import { conferirChave, conferirNoAparelho, type Conferencia } from './danfe';
import { porque } from './mensagem';

export function LeitorDaDanfe({ aoLer, nota, estilo, modelo = '55', conferir }: {
  aoLer: (c: Conferencia) => void; nota?: string; estilo?: TextStyle; modelo?: string; conferir?: (chave: string) => Promise<Conferencia>;
}) {
  const [permissao, pedirPermissao] = useCameraPermissions();
  const lido = useRef(false); // a câmera manda o mesmo código várias vezes por segundo
  const [lanterna, setLanterna] = useState(false);
  const [erro, setErro] = useState<string>();

  const falta = permissao && !permissao.granted;
  useEffect(() => {
    if (falta) pedirPermissao();
  }, [falta]);

  async function ler(texto: string) {
    if (lido.current) return;
    const c = conferirNoAparelho(texto, modelo);
    if (c.erro) return setErro(c.erro);
    lido.current = true;
    const conferida = await (conferir ?? ((chave: string) => conferirChave(chave, nota)))(c.chave).catch((e) => ({ ...c, erro: porque(e) }));
    if (conferida.erro) setErro(conferida.erro);
    else aoLer(conferida);
  }

  const aviso = erro ?? (falta ? 'Não conseguimos abrir a câmera. Permita o uso da câmera ou envie o arquivo da nota.' : undefined);
  return (
    <View>
      {permissao?.granted && (
        <>
          <CameraView
            style={{ width: '100%', aspectRatio: 4 / 3 }}
            enableTorch={lanterna}
            barcodeScannerSettings={{ barcodeTypes: ['code128'] }}
            onBarcodeScanned={({ data }) => ler(data)}
          />
          <Pressable accessibilityRole="button" onPress={() => setLanterna(!lanterna)}>
            <Text style={estilo}>{lanterna ? 'Desligar a lanterna' : 'Ligar a lanterna'}</Text>
          </Pressable>
        </>
      )}
      {aviso && (
        <Text accessibilityRole="alert" style={estilo}>
          {aviso}
        </Text>
      )}
    </View>
  );
}
