// As viagens de quem dirige pela frota de uma Empresa (rota/emissor/viagens.py). Para quem só dirige, é o Início.
import { useEffect, useState } from 'react';

import { chamar } from '../api';
import { Carregando, OssoNotas, OssoPlaca, OssoTrajeto } from '../carregando';
import { Convites, type Convite } from '../convites';
import { esquecerViagens, guardarViagem, lerViagem, pdfsDaViagem, type DaViagem } from '../guardadas';
import { EntradaDoFrete } from '../entrada-do-frete';
import { porque } from '../mensagem';
import { cadastroMudou, lerProntidao } from '../para-emitir';
import { Aviso, BotaoLink, CartoesDeNota, LinhaNota, Placa, Tela, Texto, Titulo, Trajeto } from '../pecas';
import { refazer, useVez } from '../sinal';

export type Viagem = {
  name: string; situacao: string; empresa: string; mdfe_aberto: boolean;
  origem_municipio: string; origem_uf: string; destino_municipio: string; destino_uf: string;
};
export const pontas = (v: Viagem) => [`${v.origem_municipio} (${v.origem_uf})`, `${v.destino_municipio} (${v.destino_uf})`];

export default function Viagens({ aoEntrar }: { aoEntrar?: (naEquipe: boolean) => void }) {
  const [viagens, setViagens] = useState<Viagem[]>();
  const [convites, setConvites] = useState<Convite[]>([]);
  const [erro, setErro] = useState('');
  const vez = useVez();
  useEffect(() => void lerProntidao().catch(() => undefined), []); // quem entra direto aqui, e só dirige, vê o menu dele
  useEffect(() => {
    lerViagem().then(
      (lidas: Viagem[]) => {
        setErro('');
        setViagens(lidas);
        esquecerViagens(lidas.map((v) => v.name)).catch(() => undefined);
        // Antes de perder o sinal: a viagem aberta e os PDFs dela ficam no aparelho sem ninguém abrir.
        for (const { name } of lidas.filter((v) => v.mdfe_aberto))
          lerViagem(name)
            .then((v: { documentos: DaViagem[] }) => guardarViagem(pdfsDaViagem(name, v.documentos)))
            .catch(() => undefined);
      },
      (e) => setErro(porque(e)),
    );
    chamar('rota.nucleo.empresa.convites').then(setConvites, () => undefined);
  }, [vez]);

  const abertas = viagens?.filter((v) => v.mdfe_aberto) ?? [];
  const outras = viagens?.filter((v) => !v.mdfe_aberto) ?? [];
  return (
    <Tela estreita>
      <Titulo>Suas viagens</Titulo>
      <Aviso texto={erro} />
      <Convites convites={convites} aoAceitar={(c) => (aoEntrar?.(c.papel !== 'Motorista'), cadastroMudou(), refazer())} />
      {!viagens && !erro ? (
        <Carregando oque="Buscando as suas viagens">
          <OssoPlaca><OssoTrajeto /></OssoPlaca>
          <OssoNotas n={2} />
        </Carregando>
      ) : null}
      {viagens && !viagens.length ? (
        <Placa titulo="Nenhuma viagem ainda">
          <Texto>Quando o escritório emitir uma Nota com você na direção, ela aparece aqui.</Texto>
        </Placa>
      ) : null}
      {abertas.map((v) => {
        const [de, para] = pontas(v);
        return (
          <Placa key={v.name} titulo="Na estrada">
            <Trajeto de={{ nome: de }} para={{ nome: para }} />
            <Texto apoio>{v.empresa}</Texto>
            <BotaoLink href={{ pathname: '/viagem', params: { nome: v.name } }} icone="truck" texto="Abrir a viagem" />
          </Placa>
        );
      })}
      {outras.length ? (
        <CartoesDeNota titulo="Outras viagens">
          {outras.map((v) => {
            const [de, para] = pontas(v);
            return <LinhaNota key={v.name} nota={{ name: v.name, situacao: v.situacao, origem_municipio: de, destino_municipio: para, remetente: v.empresa, documentos: [] }} href={{ pathname: '/viagem', params: { nome: v.name } }} />;
          })}
        </CartoesDeNota>
      ) : null}
      <EntradaDoFrete />
    </Tela>
  );
}
