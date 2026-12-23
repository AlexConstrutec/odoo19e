{
    'name': 'Construtec Facturación Honduras (CAI)',
    'version': '19.0.1.0.0',
    'category': 'Accounting/Localizations',
    'summary': 'Facturación con CAI del SAR (autoimpresor) para compañías de Honduras',
    'author': 'Alex Martínez',
    'website': 'https://www.linkedin.com/in/alex-martinez',
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [
        'security/ir.model.access.csv',
        'security/hn_cai_rules.xml',
        'views/hn_cai_views.xml',
        'views/account_journal_views.xml',
        'views/account_move_views.xml',
        'report/report_invoice_hn.xml',
    ],
    'installable': True,
}
