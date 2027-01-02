// A DANFE no computador: a área de soltar o XML ou o PDF e o campo da chave, no Início e em Criar nota.
import { useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Botao, Campo } from './componentes';
import { conferirChave, conferirNoAparelho, escolherArquivo, lerArquivo, type Ler } from './danfe';
import { Aviso, botoes, e, Texto } from './pecas';
import { cor, raio } from './tema';
import { porque } from './mensagem';

/** Soltar o arquivo, escolher o arquivo ou colar a chave. aoLevar recebe a leitura, para rodar aqui ou na tela da Nota. */
export function SoltarDanfe({ aoLevar }: { aoLevar: (ler: Ler) => void }) {
  const [chave, setChave] = useState('');
  const [erro, setErro] = useState('');
  const [buscando, setBuscando] = useState(false);
  const [em, setEm] = useState(false); // com o arquivo por cima da tela
  const levar = (arquivo?: string) => {
    if (!arquivo) return;
    aoLevar(async (aoEscolher, chave) => (await aoEscolher(), lerArquivo(arquivo, undefined, chave)));
  };
  const levarAgora = useRef(levar); // os ouvintes nascem uma vez; a leitura é a da última vez que a tela foi desenhada
  levarAgora.current = levar;
  // Vale soltar em qualquer lugar da tela: fora da área, o navegador abriria o arquivo e tiraria a pessoa daqui.
  // Só com a tela na frente: as de baixo continuam montadas e leriam o mesmo arquivo.
  useFocusEffect(useCallback(() => {
    if (typeof document === 'undefined' || !document.addEventListener) return;
    const sobre = (x: DragEvent) => {
      if (!x.dataTransfer?.types.includes('Files')) return;
      x.preventDefault();
      setEm(true);
    };
    const saiu = (x: DragEvent) => !x.relatedTarget && setEm(false);
    const soltou = (x: DragEvent) => {
      const arquivo = x.dataTransfer?.files[0];
      if (!arquivo) return;
      x.preventDefault();
      setEm(false);
      if (arquivo.type !== 'application/pdf' && !/\.xml$/i.test(arquivo.name)) return setErro('Solte o XML ou o PDF da nota. Para foto, use Enviar uma foto, em Criar nota.');
      const leitor = new FileReader();
      leitor.onload = () => levarAgora.current(String(leitor.result).split(',').pop());
      leitor.onerror = () => setErro('Não conseguimos abrir o arquivo. Tente de novo.');
      leitor.readAsDataURL(arquivo);
    };
    document.addEventListener('dragover', sobre);
    document.addEventListener('dragleave', saiu);
    document.addEventListener('drop', soltou);
    return () => {
      document.removeEventListener('dragover', sobre);
      document.removeEventListener('dragleave', saiu);
      document.removeEventListener('drop', soltou);
    };
  }, []));

  const buscar = async () => {
    const so = chave.toUpperCase().replace(/[^0-9A-Z]/g, '');
    const noAparelho = conferirNoAparelho(so);
    if (noAparelho.erro) return setErro(noAparelho.erro);
    setErro('');
    setBuscando(true);
    try {
      const lida = await conferirChave(so);
      if (lida.erro) return setErro(lida.erro);
      aoLevar(async () => ({ ...lida, conferencia: lida }) as Awaited<ReturnType<typeof lerArquivo>>);
    } catch (x) {
      setErro(porque(x));
    } finally {
      setBuscando(false);
    }
  };

  return (
    <View style={[estilos.solta, em && { borderColor: cor.acao, backgroundColor: cor.acaoFundo }]}>
      <View style={{ flexDirection: 'row', gap: 20 }}>
        <View style={estilos.papel} aria-hidden>
          <View style={estilos.barras} />
          {['100%', '60%', '100%'].map((width, i) => <View key={i} style={[estilos.linha, { width: width as '100%' }]} />)}
        </View>
        <View style={{ flex: 1, gap: 6, alignItems: 'flex-start' }}>
          <Text role="heading" aria-level={2} style={e.tituloPlaca}>Solte aqui o arquivo da nota (XML ou PDF)</Text>
          <Texto apoio>É o arquivo que quem vendeu a mercadoria mandou. O app lê e monta a Nota para você conferir.</Texto>
          <Botao e={DE_LADO} secundario icone="upload" texto="Escolher o arquivo" acao={async () => levar(await escolherArquivo())} />
        </View>
      </View>
      <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 10 }}>
        <View style={{ flex: 1 }}>
          <Campo e={{ ...botoes, campo: { ...StyleSheet.flatten(botoes.campo), marginBottom: 0 } }} rotulo="Ou cole os 44 números da chave" formato="chave" valor={chave} mudar={setChave} />
        </View>
        <Botao e={DE_LADO} secundario texto="Buscar" acao={buscar} ocupado={buscando} />
      </View>
      <Aviso texto={erro} />
    </View>
  );
}

// O botão ao lado do texto ou do campo, com o fundo da folha.
const DE_LADO = { ...botoes, botaoSecundario: { ...StyleSheet.flatten(botoes.botaoSecundario), backgroundColor: cor.placa } };

const estilos = StyleSheet.create({
  papel: { width: 84, height: 104, paddingVertical: 12, paddingHorizontal: 10, gap: 7, borderWidth: 1.5, borderColor: cor.controle, borderRadius: 8, backgroundColor: cor.placa },
  barras: { height: 16, backgroundColor: cor.tinta, opacity: 0.8 },
  linha: { height: 5, borderRadius: 3, backgroundColor: cor.controle, opacity: 0.55 },
  solta: { gap: 20, padding: 28, borderWidth: 2, borderStyle: 'dashed', borderColor: cor.controle, borderRadius: raio.placa, backgroundColor: cor.bloco },
});
