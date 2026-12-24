'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { Package, ChevronDown } from 'lucide-react';
import { apiGet } from '@/lib/api';
import { ENDPOINTS } from '@/lib/endpoints';
import { formatExactPrice, formatDateShort } from '@/lib/utils';
import Badge from '@/components/ui/Badge';
import Spinner from '@/components/ui/Spinner';
import { ORDER_STATUSES } from '@/lib/constants';

export default function OrdersPage() {
  const [orders, setOrders] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [expandedId, setExpandedId] = useState(null);

  useEffect(() => {
    const fetchOrders = async () => {
      setIsLoading(true);
      try {
        const data = await apiGet(`${ENDPOINTS.ORDERS.LIST}?page=${page}`);
        setOrders(data?.results || []);
        setTotalPages(data?.total_pages || 1);
      } catch {
        setOrders([]);
      } finally {
        setIsLoading(false);
      }
    };
    fetchOrders();
  }, [page]);

  return (
    <div className='space-y-8'>
      <div>
        <h1 className='text-2xl font-light uppercase tracking-widest text-text-primary mb-1'>My Orders</h1>
        <p className='text-sm text-text-muted'>Track and manage your orders.</p>
      </div>

      {isLoading ? (
        <div className='flex justify-center py-16'>
          <Spinner size='lg' className='text-accent' />
        </div>
      ) : orders.length === 0 ? (
        <div className='text-center py-16 border border-dashed border-border'>
          <Package size={40} className='text-border mx-auto mb-4' />
          <p className='text-text-muted'>No orders yet.</p>
          <Link href='/products' className='mt-4 inline-block text-xs font-semibold uppercase tracking-widest text-accent hover:underline'>
            Start Shopping
          </Link>
        </div>
      ) : (
        <div className='space-y-3'>
          {orders.map((order) => {
            const statusConfig = ORDER_STATUSES[order.status] || {
              label: 'Processing Order',
              color: 'default',
            };
            const itemSummary = order.primary_item;
            const pb = order.price_breakdown || {};
            const isExpanded = expandedId === order.id;
            const hasBreakdown = Boolean(order.price_breakdown);
            return (
              <div
                key={order.id}
                className='border border-border hover:border-accent/70 transition-colors bg-background'
              >
                <div className='flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-4 sm:p-5'>
                  <Link
                    href={`/account/orders/${order.order_number}`}
                    className='flex items-center gap-4 min-w-0 flex-1 group'
                  >
                    <div className='w-14 h-14 bg-surface border border-border/60 shrink-0 overflow-hidden flex items-center justify-center'>
                      {order.preview_image_url ? (
                        <img
                          src={order.preview_image_url}
                          alt={itemSummary?.product_name || order.order_number}
                          className='w-full h-full object-contain'
                        />
                      ) : (
                        <Package size={22} className='text-text-muted' />
                      )}
                    </div>
                    <div className='space-y-1 min-w-0'>
                      <p className='text-sm font-semibold text-text-primary group-hover:text-accent transition-colors'>
                        {order.order_number}
                      </p>
                      {itemSummary && (
                        <p className='text-xs text-text-secondary truncate'>
                          {itemSummary.product_name} · {itemSummary.color} / {itemSummary.size} × {itemSummary.quantity}
                        </p>
                      )}
                      <p className='text-xs text-text-muted'>
                        {formatDateShort(order.created_at)} · {order.item_count} item{order.item_count !== 1 ? 's' : ''}
                      </p>
                    </div>
                  </Link>
                  <div className='flex items-center justify-between sm:justify-end gap-3 pt-2 sm:pt-0 border-t sm:border-t-0 border-border/40'>
                    <span className='text-sm font-semibold text-text-primary'>
                      {formatExactPrice(order.total)}
                    </span>
                    <Badge variant={statusConfig.color} dot>
                      {statusConfig.label}
                    </Badge>
                    {hasBreakdown && (
                      <button
                        type='button'
                        onClick={() => setExpandedId(isExpanded ? null : order.id)}
                        aria-label='Toggle price breakdown'
                        className='p-1.5 text-text-muted hover:text-text-primary cursor-pointer'
                      >
                        <ChevronDown
                          size={15}
                          className={`transition-transform ${isExpanded ? 'rotate-180' : ''}`}
                        />
                      </button>
                    )}
                  </div>
                </div>

                {isExpanded && hasBreakdown && (
                  <div className='px-4 sm:px-5 pb-4 pt-3 border-t border-border/60 bg-surface text-xs space-y-1'>
                    <div className='flex justify-between text-text-secondary'>
                      <span>Base Garment ({pb.quantity || 1} × {formatExactPrice(pb.base_display_price || 0)})</span>
                      <span>{formatExactPrice(pb.base_garment_total || 0)}</span>
                    </div>
                    {Number(pb.print_total || 0) > 0 && (
                      <div className='flex justify-between text-text-secondary'>
                        <span>Custom Print(s)</span>
                        <span>{formatExactPrice(pb.print_total)}</span>
                      </div>
                    )}
                    {Number(pb.gst_amount || 0) > 0 && (
                      <div className='flex justify-between text-text-secondary'>
                        <span>GST ({Number(pb.gst_percent || 5)}%)</span>
                        <span>{formatExactPrice(pb.gst_amount)}</span>
                      </div>
                    )}
                    <div className='flex justify-between text-text-secondary'>
                      <span>Shipping ({pb.shipping_method || 'Standard'})</span>
                      <span>{Number(pb.shipping_cost || 0) === 0 ? 'Free' : formatExactPrice(pb.shipping_cost)}</span>
                    </div>
                    {Number(pb.cod_fee || 0) > 0 && (
                      <div className='flex justify-between text-amber-800'>
                        <span>COD Handling Fee</span>
                        <span>+{formatExactPrice(pb.cod_fee)}</span>
                      </div>
                    )}
                    <div className='flex justify-between font-semibold text-text-primary border-t border-border pt-1.5'>
                      <span>Total</span>
                      <span>{formatExactPrice(pb.total || order.total)}</span>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className='flex gap-2 justify-center pt-4'>
          <button
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            disabled={page === 1}
            className='px-4 py-2 border border-border text-sm disabled:opacity-40 hover:border-primary transition-colors'
          >
            Previous
          </button>
          <span className='px-4 py-2 text-sm text-text-muted'>
            {page} / {totalPages}
          </span>
          <button
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            disabled={page === totalPages}
            className='px-4 py-2 border border-border text-sm disabled:opacity-40 hover:border-primary transition-colors'
          >
            Next
          </button>
        </div>
      )}
    </div>
  );
}
