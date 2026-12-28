export default async function handler(req, res) {
  const {
    page = '1',
    size = '20',
    q = '',
    category = '',
    location = '',
    sort = 'date',
  } = req.query || {};

  const pageNum = Math.max(1, parseInt(page, 10) || 1);
  const sizeNum = Math.min(100, Math.max(1, parseInt(size, 10) || 20));
  const from = (pageNum - 1) * sizeNum;

  const must = [{ exists: { field: 'pub_date' } }];
  const queryString = String(q || '').trim();
  if (queryString) {
    must.push({
      query_string: {
        query: queryString,
        fields: ['title^2', 'description', 'company'],
        default_operator: 'AND',
      },
    });
  }

  const filter = [];
  const categoryName = String(category || '').trim();
  if (categoryName) filter.push({ term: { 'category_name.raw': categoryName } });
  const locationName = String(location || '').trim();
  if (locationName) filter.push({ term: { locations: locationName } });

  const source = [
    'slug', 'company', 'title', 'description', 'category_name', 'locations',
    'tags', 'location_base', 'position_type', 'experience_level', 'salary_range',
    'pub_date', 'apply_url', 'premium', 'expired', 'id', 'url', 'source',
    'original_source', 'brand_logo',
  ];
  const sourceParam = encodeURIComponent(source.join(','));
  const url = `https://www.workingnomads.com/jobsapi/_search?_source=${sourceParam}&_source_exclude=description`;

  const body = {
    sort: sort === 'premium' ? [{ premium: { order: 'desc' } }, { pub_date: { order: 'desc' } }] : [{ pub_date: { order: 'desc' } }],
    size: sizeNum,
    from,
    track_total_hits: true,
    query: { bool: { must, filter } },
  };

  try {
    const upstream = await fetch(url, {
      method: 'POST',
      headers: {
        'accept': 'application/json, text/plain, */*',
        'content-type': 'application/json;charset=UTF-8',
        'origin': 'https://www.workingnomads.com',
        'referer': 'https://www.workingnomads.com/jobs',
        'user-agent': 'Mozilla/5.0 (compatible; RemoteRadar/1.0)',
      },
      body: JSON.stringify(body),
    });

    if (!upstream.ok) {
      const text = await upstream.text();
      res.status(upstream.status).json({ error: 'upstream_error', status: upstream.status, detail: text.slice(0, 500) });
      return;
    }

    const data = await upstream.json();
    const hits = (data.hits && data.hits.hits) || [];
    const total = (data.hits && data.hits.total && data.hits.total.value) || 0;
    const jobs = hits.map((hit) => {
      const s = hit._source || {};
      return {
        id: s.id,
        title: s.title || '',
        company: s.company || '',
        category: s.category_name || '',
        locations: Array.isArray(s.locations) ? s.locations : [],
        tags: Array.isArray(s.tags) ? s.tags : [],
        position_type: s.position_type || '',
        experience_level: s.experience_level || '',
        salary_range: s.salary_range || '',
        pub_date: s.pub_date || null,
        apply_url: s.apply_url || '',
        url: s.url || (s.slug ? `https://www.workingnomads.com/jobs/${s.slug}` : ''),
        slug: s.slug || '',
        premium: !!s.premium,
      };
    });

    res.setHeader('Cache-Control', 's-maxage=30, stale-while-revalidate=60');
    res.status(200).json({
      total,
      page: pageNum,
      page_size: sizeNum,
      pages: Math.max(1, Math.ceil(total / sizeNum)),
      count: jobs.length,
      jobs,
      fetched_at: new Date().toISOString(),
    });
  } catch (err) {
    res.status(502).json({ error: 'fetch_failed', message: err && err.message ? err.message : String(err) });
  }
}
