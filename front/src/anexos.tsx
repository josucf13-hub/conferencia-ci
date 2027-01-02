// As fotos, os prints e os PDF que vão com o chamado. Ficam só na memória da tela até o envio; quem confere o tipo é o servidor.
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { escolherArquivo } from './arquivo';
import { Botao } from './componentes';
import { Icone } from './icone';
import { desenhar } from './imagem';
import { porque } from './mensagem';
import { Aviso, botoes, e, Texto } from './pecas';
import { novoId } from './servidor';
import { alvo, cor } from './tema';

export type Anexo = { id: string; nome: string; tamanho: number; base64: string };
const MAXIMO = 3; // os mesmos limites de rota/nucleo/anexos_do_chamado.py
const MAX_BYTES = 10 * 1024 * 1024;
const LADO = 2400; // a letra do print e a da nota continuam legíveis

const emTamanho = (bytes: number) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} MB`;

const emBase64 = (arquivo: Blob) =>
  new Promise<string>((pronto, falhou) => {
    const leitor = new FileReader();
    leitor.onload = () => pronto(String(leitor.result).split(',').pop()!);
    leitor.onerror = () => falhou(new Error('Não conseguimos abrir o arquivo. Tente de novo.'));
    leitor.readAsDataURL(arquivo);
  });

/** A foto sai do aparelho menor e já sem o lugar onde foi tirada; a que o navegador não abre vai como está, e o servidor decide. */
async function preparar(arquivo: File): Promise<Blob> {
  if (!arquivo.type.startsWith('image/')) return arquivo;
  const tela = await desenhar(arquivo, LADO).catch(() => undefined);
  return (tela && (await new Promise<Blob | null>((pronto) => tela.toBlob(pronto, 'image/jpeg', 0.88)))) || arquivo;
}

export function Anexos({ anexos, mudar, parado }: { anexos: Anexo[]; mudar: (trocar: (antes: Anexo[]) => Anexo[]) => void; parado?: boolean }) {
  const [abrindo, setAbrindo] = useState(false);
  const [erro, setErro] = useState('');
  const adicionar = async () => {
    setErro('');
    const escolhido = await escolherArquivo(['image/*', 'application/pdf']);
    if (!escolhido) return;
    setAbrindo(true);
    try {
      // No app instalado vem só o base64: quem tira o lugar da foto é o servidor.
      const pronto = escolhido.arquivo && (await preparar(escolhido.arquivo));
      const tamanho = pronto?.size ?? Math.floor((escolhido.base64.length * 3) / 4);
      if (anexos.reduce((soma, a) => soma + a.tamanho, tamanho) > MAX_BYTES) throw new Error('Os arquivos passam de 10 MB juntos. Tire um deles ou mande um menor.');
      const novo = { id: novoId(), nome: escolhido.nome, tamanho, base64: pronto ? await emBase64(pronto) : escolhido.base64 };
      mudar((antes) => [...antes, novo]);
    } catch (falha) {
      setErro(porque(falha));
    }
    setAbrindo(false);
  };
  return (
    <View style={{ gap: 8 }}>
      {anexos.map((a) => (
        <View key={a.id} style={estilos.linha}>
          <View style={e.encolhe}>
            <Text style={e.texto} numberOfLines={1}>{a.nome}</Text>
            <Texto apoio>{emTamanho(a.tamanho)}</Texto>
          </View>
          <Pressable role="button" aria-label={`Tirar ${a.nome}`} disabled={parado} onPress={() => (setErro(''), mudar((antes) => antes.filter((x) => x.id !== a.id)))} style={estilos.tirar}>
            <Icone nome="trash-2" cor={cor.erro} />
          </Pressable>
        </View>
      ))}
      {anexos.length < MAXIMO ? (
        <Botao e={botoes} secundario icone="image" texto={abrindo ? 'Abrindo o arquivo' : 'Adicionar foto ou arquivo'} acao={() => void adicionar()} ocupado={abrindo || parado} />
      ) : null}
      <Texto apoio>Foto, print ou PDF: até 3 arquivos, 10 MB no total. A foto pode mostrar CPF ou chave da nota. Mande só o que ajuda.</Texto>
      <Aviso texto={erro} />
    </View>
  );
}

const estilos = StyleSheet.create({
  linha: { flexDirection: 'row', alignItems: 'center', gap: 12, borderWidth: 1, borderColor: cor.linha, borderRadius: 12, paddingLeft: 12, paddingVertical: 6 },
  tirar: { minWidth: alvo.minimo, minHeight: alvo.minimo, alignItems: 'center', justifyContent: 'center' },
});
