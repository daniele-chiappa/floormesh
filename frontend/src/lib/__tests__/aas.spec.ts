import { describe, expect, it } from 'vitest'

import {
  designation,
  documents,
  encodeId,
  fileLink,
  kindOf,
  label,
  ordered,
  readerLanguages,
  rows,
  text,
  type AasSubmodel,
} from '../aas'

const EN = ['en-us']

const nameplate: AasSubmodel = {
  modelType: 'Submodel',
  id: 'urn:sm:nameplate',
  idShort: 'Nameplate',
  semanticId: { keys: [{ value: 'https://admin-shell.io/idta/nameplate/3/0/Nameplate' }] },
  submodelElements: [
    {
      modelType: 'MultiLanguageProperty',
      idShort: 'ManufacturerName',
      value: [
        { language: 'de', text: 'Pressen Rossi' },
        { language: 'en', text: 'Presse Rossi' },
      ],
    },
    { modelType: 'Property', idShort: 'SerialNumber', value: 'PR-2024-117' },
    { modelType: 'Property', idShort: 'HardwareVersion', value: '' }, // nothing to show
    {
      modelType: 'SubmodelElementCollection',
      idShort: 'AddressInformation',
      value: [{ modelType: 'Property', idShort: 'CityTown', value: 'Brescia' }],
    },
    {
      modelType: 'File',
      idShort: 'CompanyLogo',
      contentType: 'image/png',
      value: '/aasx/logo.png',
    },
  ],
}

const documentation: AasSubmodel = {
  modelType: 'Submodel',
  idShort: 'HandoverDocumentation',
  semanticId: { keys: [{ value: '0173-1#01-AHF578#001' }] },
  submodelElements: [
    {
      modelType: 'SubmodelElementCollection',
      idShort: 'Document01',
      value: [
        {
          modelType: 'SubmodelElementCollection',
          idShort: 'DocumentVersion01',
          value: [
            { modelType: 'MultiLanguageProperty', idShort: 'Title', value: [{ language: 'en', text: 'Operating manual' }] },
            { modelType: 'File', idShort: 'DigitalFile', contentType: 'application/pdf', value: '/aasx/manual.pdf' },
          ],
        },
      ],
    },
    { modelType: 'SubmodelElementCollection', idShort: 'Document02', value: [] }, // no file
  ],
} // prettier-ignore

describe('Asset Administration Shells, as a window shows them', () => {
  it('knows IDTA’s templates and puts them first', () => {
    const other: AasSubmodel = { idShort: 'Maintenance' }
    const technical: AasSubmodel = {
      semanticId: { keys: [{ value: 'https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2' }] },
    }
    expect([nameplate, documentation, other, technical].map(kindOf)).toEqual([
      'nameplate',
      'documentation',
      'other',
      'technical',
    ])
    expect(ordered([other, documentation, technical, nameplate])).toEqual([
      nameplate,
      technical,
      documentation,
      other,
    ])
  })

  it('names elements for people', () => {
    expect(label({ idShort: 'ManufacturerProductDesignation' }, EN)).toBe(
      'Manufacturer product designation',
    )
    expect(label({ idShort: 'URIOfTheProduct' }, EN)).toBe('URI of the product')
    expect(label({ idShort: 'Speed_max' }, EN)).toBe('Speed max')
    const named = {
      idShort: 'X',
      displayName: [
        { language: 'en', text: 'Rated power' },
        { language: 'de', text: 'Nennleistung' },
      ],
    }
    expect(label(named, EN)).toBe('Rated power')
    expect(label(named, ['de-at'])).toBe('Nennleistung')
    expect(label({}, EN, 2)).toBe('#3')
    expect(text([{ language: 'it', text: 'ciao' }], ['de'])).toBe('ciao') // the first, at worst
    expect(text('not a list', EN)).toBeNull()
    expect(text([], EN)).toBeNull()
  })

  it('lists the languages the browser prefers, in order', () => {
    expect(readerLanguages({ languages: ['fr-CH', 'de_CH', ' EN '], language: 'fr-CH' })).toEqual([
      'fr-ch',
      'de-ch',
      'en',
    ])
    expect(readerLanguages({ language: 'it_IT' })).toEqual(['it-it'])
    expect(readerLanguages({ languages: [], language: '' })).toEqual([])
    expect(readerLanguages({})).toEqual([])
  })

  it("shows a text in the reader's first language it has, else English, else the first", () => {
    const texts = [
      { language: 'de', text: 'Nennleistung' },
      { language: 'en', text: 'Rated power' },
      { language: 'it-IT', text: 'Potenza nominale' },
    ]
    expect(text(texts, ['it-ch'])).toBe('Potenza nominale') // its language, another region
    expect(text(texts, ['fr-ch', 'de-ch'])).toBe('Nennleistung') // the reader's second
    expect(text(texts, ['fr-fr'])).toBe('Rated power')
    expect(text(texts, [])).toBe('Rated power')
    expect(text(texts.slice(0, 1), ['fr-fr'])).toBe('Nennleistung')
    expect(text([{ language: 'EN_us', text: 'Rated power' }, ...texts.slice(0, 1)], [])).toBe(
      'Rated power',
    )
  })

  it('prefers the tag the reader gives, and tells languages apart by their whole code', () => {
    const chinese = [
      { language: 'zh-CN', text: '额定功率' },
      { language: 'zh-TW', text: '額定功率' },
    ]
    expect(text(chinese, ['zh-tw'])).toBe('額定功率')
    expect(text(chinese, ['zh'])).toBe('额定功率')
    const finnish = [
      { language: 'fil', text: 'Na-rate na lakas' },
      { language: 'fi', text: 'Nimellisteho' },
    ]
    expect(text(finnish, ['fi-fi'])).toBe('Nimellisteho') // not Filipino
  })

  it('makes rows of a submodel, its groups’ under them', () => {
    expect(rows(nameplate.submodelElements, EN)).toEqual([
      { depth: 0, label: 'Manufacturer name', value: 'Presse Rossi', file: null, group: false },
      { depth: 0, label: 'Serial number', value: 'PR-2024-117', file: null, group: false },
      { depth: 0, label: 'Address information', value: null, file: null, group: true },
      { depth: 1, label: 'City town', value: 'Brescia', file: null, group: false },
      {
        depth: 0,
        label: 'Company logo',
        value: null,
        file: { path: '/aasx/logo.png', contentType: 'image/png' },
        group: false,
      },
    ])
    expect(rows(nameplate.submodelElements, ['de-de'])[0]!.value).toBe('Pressen Rossi')
    const range = rows([{ modelType: 'Range', idShort: 'Temperature', min: '5', max: '40' }], EN)
    expect(range[0]!.value).toBe('5 – 40')
  })

  it('names the asset as its nameplate does', () => {
    const designated: AasSubmodel = {
      ...nameplate,
      submodelElements: [
        { modelType: 'MultiLanguageProperty', idShort: 'ManufacturerProductDesignation', value: [{ language: 'en', text: 'MC-500' }] },
      ],
    } // prettier-ignore
    expect(designation([documentation, designated], EN)).toBe('MC-500')
    expect(designation([nameplate], EN)).toBeNull()
  })

  it('lists the documents of a handover documentation with their files', () => {
    expect(documents(documentation, EN)).toEqual([
      {
        title: 'Operating manual',
        files: [{ path: '/aasx/manual.pdf', contentType: 'application/pdf' }],
      },
    ])
    const many: AasSubmodel = {
      submodelElements: Array.from({ length: 600 }, (_, i) => ({
        modelType: 'SubmodelElementCollection',
        idShort: `Document${i}`,
        value: [{ modelType: 'File', idShort: 'DigitalFile', value: `/aasx/${i}.pdf` }],
      })),
    }
    expect(documents(many, EN)).toHaveLength(500)
  })

  it('links files the shell holds through the server, URLs as they are', () => {
    const served = (path: string) => `/served${path}`
    const held = new Set(['/aasx/manual.pdf'])
    expect(fileLink('/aasx/manual.pdf', held, served)).toBe('/served/aasx/manual.pdf')
    expect(fileLink('https://example.com/m.pdf', held, served)).toBe('https://example.com/m.pdf')
    expect(fileLink('/aasx/missing.pdf', held, served)).toBeNull()
    expect(fileLink('javascript:alert(1)', held, served)).toBeNull()
  })

  it('encodes ids as the AAS API does', () => {
    expect(encodeId('urn:example:aas:press-1')).toBe('dXJuOmV4YW1wbGU6YWFzOnByZXNzLTE')
    expect(encodeId('https://x.com/aas/è?a=1')).toBe('aHR0cHM6Ly94LmNvbS9hYXMvw6g_YT0x')
  })
})
