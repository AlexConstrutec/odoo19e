{
    'name': 'Construtec Flota (Enterprise)',
    'version': '19.0.2.3.0',
    'category': 'Human Resources/Fleet',
    'summary': 'Cargo por kilómetro (lo define Finanzas), ubicación GPS del parqueo y odómetro inicial del vehículo',
    'author': 'Alex Martínez',
    'license': 'LGPL-3',
    'depends': ['fleet', 'account', 'construtec_analytic_geo_19', 'construtec_ticket_billing_19'],
    'data': [
        'views/fleet_vehicle_views.xml',
    ],
    'installable': True,
    'application': False,
}
